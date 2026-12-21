"""Unit tests for the convergent character tree."""

from __future__ import annotations

from pulse.document import Document, DocumentError


def test_concurrent_inserts_converge_in_any_order() -> None:
    left = Document()
    right = Document()

    shared = left.next_id("left")
    left.apply_insert(shared, None, "A")
    right.apply_insert(shared, None, "A")

    left_ids = [left.next_id("left") for _ in range(3)]
    right_ids = [right.next_id("right") for _ in range(3)]

    left.apply_insert(left_ids[0], shared, "1")
    left.apply_insert(left_ids[1], left_ids[0], "2")
    left.apply_insert(left_ids[2], left_ids[1], "3")
    right.apply_insert(right_ids[0], shared, "x")
    right.apply_insert(right_ids[1], right_ids[0], "y")
    right.apply_insert(right_ids[2], shared, "z")

    # Each writer's own inserts travel in causal order.
    for node_id in right_ids:
        node = right._nodes[node_id]
        left.apply_insert(node.id, node.after, node.ch)
    for node_id in left_ids:
        node = left._nodes[node_id]
        right.apply_insert(node.id, node.after, node.ch)

    assert left.text() == right.text()
    assert len(left.text()) == 7


def test_tombstones_keep_children_anchored() -> None:
    document = Document()
    first = document.next_id("a")
    document.apply_insert(first, None, "a")
    deleted = document.next_id("a")
    document.apply_insert(deleted, first, "m")
    last = document.next_id("a")
    document.apply_insert(last, deleted, "z")

    assert document.text() == "amz"
    assert document.apply_delete(deleted) is True
    assert document.text() == "az"
    # Deleting twice is harmless and reports no change.
    assert document.apply_delete(deleted) is False
    # A new insert anchored to the tombstone still lands between a and z.
    between = document.next_id("b")
    document.apply_insert(between, deleted, "b")
    assert document.text() == "abz"


def test_anchor_at_and_cursor_index_round_trip() -> None:
    document = Document()
    previous = None
    for ch in "abc":
        node_id = document.next_id("a")
        document.apply_insert(node_id, previous, ch)
        previous = node_id

    visible = document.visible()
    for index, (node_id, _ch) in enumerate(visible, start=1):
        assert document.anchor_at(index) == node_id
        assert document.cursor_index(node_id) == index
    assert document.anchor_at(0) is None
    assert document.cursor_index(None) == 0
    assert document.anchor_at(99) == visible[-1][0]


def test_snapshot_round_trip_keeps_tombstones() -> None:
    document = Document()
    first = document.next_id("a")
    second = document.next_id("a")
    document.apply_insert(first, None, "h")
    document.apply_insert(second, first, "i")
    document.apply_delete(first)

    restored = Document.from_snapshot(document.snapshot())
    assert restored.text() == "i"
    assert restored.snapshot() == document.snapshot()


def test_invalid_inserts_are_rejected() -> None:
    document = Document()
    try:
        document.apply_insert(document.next_id("a"), None, "ab")
    except DocumentError:
        pass
    else:
        raise AssertionError("multi-character insert was accepted")
    try:
        document.apply_insert(document.next_id("a"), "missing-anchor", "x")
    except DocumentError:
        pass
    else:
        raise AssertionError("unknown anchor was accepted")


def test_from_text_seeds_a_document_that_round_trips() -> None:
    seeded = Document.from_text("hello\nworld")
    assert seeded.text() == "hello\nworld"
    rebuilt = Document.from_snapshot(seeded.snapshot())
    assert rebuilt.text() == "hello\nworld"
    # Seeded nodes leave room for new edits after any position.
    rebuilt.apply_insert(rebuilt.next_id("guest"), rebuilt.anchor_at(5), "!")
    assert rebuilt.text() == "hello!\nworld"
