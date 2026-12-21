"""A tiny character tree that converges without a central lock.

Each inserted character remembers the character to its left. Children of the
same character are ordered by a Lamport-style id, so two people can type at the
same time and both screens end up with the same text regardless of message
order. Deleted characters become tombstones: they disappear from the page but
remain as anchors for edits that were typed before the deletion arrived.
"""

from __future__ import annotations

from dataclasses import dataclass


class DocumentError(ValueError):
    """An edit that cannot be applied to the current document."""


@dataclass
class Node:
    id: str
    after: str | None
    ch: str
    deleted: bool = False


class Document:
    """An ordered set of single-character nodes with tombstones."""

    def __init__(self) -> None:
        self._nodes: dict[str, Node] = {}
        self._children: dict[str | None, list[str]] = {None: []}
        self._clock = 0

    @classmethod
    def from_text(cls, text: str) -> "Document":
        """Build a document seeded with existing text, one node per character."""
        document = cls()
        previous: str | None = None
        for ch in text:
            node_id = document.next_id("seed")
            document.apply_insert(node_id, previous, ch)
            previous = node_id
        return document

    @classmethod
    def from_snapshot(cls, items: list[dict[str, object]]) -> "Document":
        """Rebuild a document from a server snapshot."""
        document = cls()
        # A child's id is always newer than its parent's id, so sorting by id
        # ensures every anchor exists before the node that points at it.
        for item in sorted(items, key=lambda entry: str(entry.get("id", ""))):
            document.apply_insert(
                str(item["id"]),
                str(item["after"]) if item.get("after") is not None else None,
                str(item["ch"]),
            )
            if item.get("deleted"):
                document.apply_delete(str(item["id"]))
        return document

    def snapshot(self) -> list[dict[str, object]]:
        """Return a JSON-ready copy of the full tree, tombstones included."""
        return [
            {
                "id": node.id,
                "after": node.after,
                "ch": node.ch,
                "deleted": node.deleted,
            }
            for node in (self._nodes[key] for key in sorted(self._nodes))
        ]

    def next_id(self, client_id: str) -> str:
        """Allocate a new id newer than every id this document has seen."""
        self._clock += 1
        return f"{self._clock:012d}-{client_id}"

    def apply_insert(self, node_id: str, after: str | None, ch: str) -> bool:
        """Insert one character after `after`; return False if already known."""
        if node_id in self._nodes:
            return False
        if not isinstance(ch, str) or len(ch) != 1:
            raise DocumentError("an insert must contain exactly one character")
        if after is not None and after not in self._nodes:
            raise DocumentError(f"unknown anchor {after!r}")
        node = Node(id=node_id, after=after, ch=ch)
        self._nodes[node_id] = node
        children = self._children.setdefault(after, [])
        children.append(node_id)
        children.sort(reverse=True)
        self._observe(node_id)
        return True

    def apply_delete(self, node_id: str) -> bool:
        """Mark a character deleted; return False if it was already gone."""
        node = self._nodes.get(node_id)
        if node is None or node.deleted:
            return False
        node.deleted = True
        return True

    def contains(self, node_id: str) -> bool:
        return node_id in self._nodes

    def is_deleted(self, node_id: str) -> bool:
        node = self._nodes.get(node_id)
        return node is None or node.deleted

    def _observe(self, node_id: str) -> None:
        head = node_id.split("-", 1)[0]
        if head.isdigit():
            self._clock = max(self._clock, int(head))

    def _ordered_ids(self) -> list[str]:
        result: list[str] = []
        stack = list(reversed(self._children.get(None, [])))
        while stack:
            node_id = stack.pop()
            result.append(node_id)
            children = self._children.get(node_id, [])
            for child in reversed(children):
                stack.append(child)
        return result

    def visible(self) -> list[tuple[str, str]]:
        """Return visible (id, character) pairs in reading order."""
        return [
            (node.id, node.ch)
            for node in (self._nodes[key] for key in self._ordered_ids())
            if not node.deleted
        ]

    def text(self) -> str:
        return "".join(ch for _node_id, ch in self.visible())

    def anchor_at(self, index: int) -> str | None:
        """Return the id immediately left of the cursor at `index`."""
        visible = self.visible()
        if index <= 0 or not visible:
            return None
        if index >= len(visible):
            return visible[-1][0]
        return visible[index - 1][0]

    def cursor_index(self, anchor: str | None) -> int:
        """Resolve a left-neighbour anchor to a visible cursor position."""
        if anchor is None:
            return 0
        if anchor not in self._nodes:
            return 0
        visible_before = 0
        for node_id in self._ordered_ids():
            node = self._nodes[node_id]
            if node_id == anchor:
                return visible_before + (0 if node.deleted else 1)
            if not node.deleted:
                visible_before += 1
        return 0
