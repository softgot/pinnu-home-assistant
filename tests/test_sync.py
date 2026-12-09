"""Ändringarna mot en påhittad Pinnu, med någon annan som ändrar samtidigt."""

import asyncio
import unittest

from support import FakePinnu, load, note_id

client_module = load("client")
protocol = load("protocol")
sync = load("sync")
parse = load("checklist").parse_tasks


class Case(unittest.TestCase):
    def setUp(self):
        self.pinnu = FakePinnu()
        self.client = client_module.PinnuClient(self.pinnu.post)

    def run_(self, coroutine):
        return asyncio.run(coroutine)

    def writes(self):
        return [c for c in self.pinnu.calls if c != "read_notes"]


class Update(Case):
    def test_tick_changes_only_that_line(self):
        key = self.pinnu.add(1, "Handla\n- [ ] Mjölk\n- [ ] Mjölkchoklad\n")
        ref = parse(self.pinnu.body(key))[0]
        self.run_(sync.update_item(self.client, key, ref, "Mjölk", True))
        self.assertEqual(self.pinnu.body(key), "Handla\n- [x] Mjölk\n- [ ] Mjölkchoklad\n")
        self.assertEqual(self.writes(), ["edit_note"])

    def test_edit_on_the_phone_at_the_same_time_is_kept(self):
        key = self.pinnu.add(1, "Handla\n- [ ] a\n- [ ] b\n")
        ref = parse(self.pinnu.body(key))[0]
        self.pinnu.before_write = lambda: self.pinnu.change(key, "Handla!\n- [ ] a\n- [ ] b\n- [ ] c\n")
        self.run_(sync.update_item(self.client, key, ref, None, True))
        self.assertEqual(self.pinnu.body(key), "Handla!\n- [x] a\n- [ ] b\n- [ ] c\n")

    def test_last_line_conflict_reads_again(self):
        key = self.pinnu.add(1, "- [ ] a\n- [ ] b")
        ref = parse(self.pinnu.body(key))[1]
        self.pinnu.before_write = lambda: self.pinnu.change(key, "- [ ] a\n- [ ] b\n- [ ] c")
        self.run_(sync.update_item(self.client, key, ref, None, True))
        self.assertEqual(self.pinnu.body(key), "- [ ] a\n- [x] b\n- [ ] c")
        self.assertEqual(self.writes(), ["write_note", "edit_note"])

    def test_renamed_on_the_phone_means_nothing_is_written(self):
        key = self.pinnu.add(1, "x\n- [ ] a\n")
        ref = parse(self.pinnu.body(key))[0]
        self.pinnu.change(key, "x\n- [ ] a, två\n")
        with self.assertRaises(sync.ItemChanged):
            self.run_(sync.update_item(self.client, key, ref, None, True))
        self.assertEqual(self.writes(), [])

    def test_already_ticked_on_the_phone(self):
        key = self.pinnu.add(1, "- [ ] a")
        ref = parse(self.pinnu.body(key))[0]
        self.pinnu.change(key, "- [x] a")
        self.run_(sync.update_item(self.client, key, ref, None, True))
        self.assertEqual(self.writes(), [])

    def test_rename_keeps_indent_and_marker(self):
        key = self.pinnu.add(1, "x\n  * [x] gammal\ny")
        ref = parse(self.pinnu.body(key))[0]
        self.run_(sync.update_item(self.client, key, ref, "ny\nrad", True))
        self.assertEqual(self.pinnu.body(key), "x\n  * [x] ny rad\ny")

    def test_no_change_no_call(self):
        key = self.pinnu.add(1, "- [ ] a")
        self.run_(sync.update_item(self.client, key, parse("- [ ] a")[0], "a", False))
        self.assertEqual(self.pinnu.calls, [])

    def test_empty_text(self):
        key = self.pinnu.add(1, "- [ ] a")
        with self.assertRaises(sync.EmptyItem):
            self.run_(sync.update_item(self.client, key, parse("- [ ] a")[0], "  \n ", False))

    def test_read_only_is_never_written(self):
        key = self.pinnu.add(1, "- [ ] a", read_only=True)
        with self.assertRaises(protocol.ReadOnly):
            self.run_(sync.update_item(self.client, key, parse("- [ ] a")[0], None, True))
        self.assertEqual(self.writes(), [])

    def test_trashed_and_unshared_notes(self):
        key = self.pinnu.add(1, "- [ ] a", trashed=True)
        for target in (key, note_id(9)):
            with self.assertRaises(protocol.NoteGone):
                self.run_(sync.update_item(self.client, target, parse("- [ ] a")[0], None, True))

    def test_a_note_that_cannot_be_rewritten_whole(self):
        key = self.pinnu.add(1, "- [ ] a </note>")
        with self.assertRaises(sync.UnsafeRewrite):
            self.run_(sync.update_item(self.client, key, parse(self.pinnu.body(key))[0], None, True))
        self.assertEqual(self.pinnu.body(key), "- [ ] a </note>")

    def test_gives_up_when_the_note_keeps_changing(self):
        key = self.pinnu.add(1, "- [ ] a")

        def again():
            self.pinnu.change(key, "- [ ] a")
            self.pinnu.before_write = again

        self.pinnu.before_write = again
        with self.assertRaises(protocol.Conflict):
            self.run_(sync.update_item(self.client, key, parse("- [ ] a")[0], None, True))
        self.assertEqual(self.writes(), ["write_note"] * sync.ATTEMPTS)


class CreateAndDelete(Case):
    def test_create(self):
        key = self.pinnu.add(1, "- [ ] a\n")
        self.run_(sync.create_item(self.client, key, "Ägg"))
        self.assertEqual(self.pinnu.body(key), "- [ ] a\n- [ ] Ägg")
        self.assertEqual(self.writes(), ["append_to_note"])

    def test_delete_one(self):
        key = self.pinnu.add(1, "x\n- [x] a\n- [ ] b\n")
        self.run_(sync.delete_items(self.client, key, [parse(self.pinnu.body(key))[0]]))
        self.assertEqual(self.pinnu.body(key), "x\n- [ ] b\n")

    def test_clear_completed_keeps_what_was_unticked_meanwhile(self):
        key = self.pinnu.add(1, "- [x] a\n- [x] b\n- [x] a\n- [ ] d")
        done = [t for t in parse(self.pinnu.body(key)) if t.checked]
        self.pinnu.change(key, "- [x] a\n- [ ] b\n- [x] a\n- [ ] d")
        self.run_(sync.delete_items(self.client, key, done))
        self.assertEqual(self.pinnu.body(key), "- [ ] b\n- [ ] d")

    def test_delete_what_is_already_gone(self):
        key = self.pinnu.add(1, "- [ ] b")
        self.run_(sync.delete_items(self.client, key, parse("- [x] a")))
        self.assertEqual(self.writes(), [])


class Client(Case):
    def test_pages_and_batches(self):
        for n in range(1, 231):
            self.pinnu.add(n, "- [ ] a")
        entries = self.run_(self.client.list_notes())
        self.assertEqual(len(entries), 230)
        self.assertEqual(len(self.run_(self.client.read_notes([e.id for e in entries]))), 230)
        self.assertEqual(self.pinnu.calls.count("list_notes"), 2)
        self.assertEqual(self.pinnu.calls.count("read_notes"), 5)

    def test_http_errors(self):
        for status, kind in ((401, protocol.AuthError), (500, protocol.CannotConnect), (302, protocol.CannotConnect)):
            self.pinnu.status = status
            with self.assertRaises(kind):
                self.run_(self.client.list_notes())


if __name__ == "__main__":
    unittest.main()
