"""Vilka lappar som visas, och att filerna för Home Assistant och HACS hänger ihop."""

import json
import unittest

from support import PACKAGE_DIR, load, note_id

protocol = load("protocol")
selection = load("selection")
Note, Choice = protocol.Note, selection.Choice

LIST, PLAIN = "- [ ] a", "Lycka till!"


def note(n, body=LIST, **flags):
    return Note(note_id(n), body=body, **flags)


class Choose(unittest.TestCase):
    def shown(self, notes, options, known=()):
        shown, dropped = selection.choose(notes, Choice.from_options(options), {note_id(n) for n in known})
        return sorted(shown), sorted(dropped)

    def test_the_default_is_only_the_household_board(self):
        notes = [note(1, household=True), note(2), note(3, PLAIN, household=True)]
        self.assertEqual(self.shown(notes, {}), ([note_id(1)], []))

    def test_chosen_lists_even_when_empty(self):
        options = {"household": False, "notes": [note_id(2)]}
        self.assertEqual(self.shown([note(1, household=True), note(2, "")], options), ([note_id(2)], []))

    def test_all_lists_but_not_archived(self):
        notes = [note(1), note(2, archived=True), note(3, PLAIN)]
        self.assertEqual(self.shown(notes, {"all_checklists": True}), ([note_id(1)], []))

    def test_all_lists_skips_e_mail_and_web_pages_unless_picked(self):
        notes = [note(1, origin="email"), note(2, origin="web"), note(3, edited_by="email"),
                 note(4, edited_by="web"), note(5, edited_by="other_person")]
        self.assertEqual(self.shown(notes, {"all_checklists": True}), ([note_id(5)], []))
        picked = {"all_checklists": True, "notes": [note_id(2)]}
        self.assertEqual(self.shown(notes, picked), ([note_id(2), note_id(5)], []))
        # Redan visad förut: tas bort.
        self.assertEqual(self.shown(notes[:1], {"all_checklists": True}, known=[1]), ([], [note_id(1)]))

    def test_the_household_board_is_shown_whoever_wrote_it(self):
        notes = [note(1, household=True, origin="email"), note(2, household=True, edited_by="other_person")]
        for options in ({}, {"all_checklists": True}):
            self.assertEqual(self.shown(notes, options), ([note_id(1), note_id(2)], []))
        self.assertEqual(self.shown(notes, {"household": False, "all_checklists": True}), ([note_id(2)], []))

    def test_an_emptied_shopping_list_stays(self):
        self.assertEqual(self.shown([note(1, "", household=True)], {}, known=[1]), ([note_id(1)], []))

    def test_deselected_lists_are_reported_but_unreachable_ones_are_not(self):
        notes = [note(1, household=True), note(2, missing=True), note(3, trashed=True, household=True)]
        self.assertEqual(self.shown(notes, {"household": False}, known=[1, 2, 3]), ([], [note_id(1)]))

    def test_candidates(self):
        entries = [protocol.Entry("a", True, True), protocol.Entry("b", True, False), protocol.Entry("c", False, True)]
        self.assertEqual(Choice.from_options({}).candidates(entries), {"a"})
        self.assertEqual(Choice.from_options({"all_checklists": True}).candidates(entries), {"a", "b"})
        self.assertFalse(Choice.from_options({"household": False, "notes": ["a"]}).discovers)

    def test_title(self):
        self.assertEqual(selection.title_of(note(1, title=" Handla \n idag ")), "Handla idag")
        self.assertEqual(selection.title_of(note(1)), "Checklist 7e57")


class Files(unittest.TestCase):
    def read(self, path):
        return json.loads(path.read_text(encoding="utf-8"))

    def test_manifest(self):
        manifest = self.read(PACKAGE_DIR / "manifest.json")
        keys = list(manifest)
        self.assertEqual(keys[:2], ["domain", "name"])
        self.assertEqual(keys[2:], sorted(keys[2:]))
        for key in ("documentation", "issue_tracker", "codeowners", "version"):
            self.assertTrue(manifest[key], key)
        self.assertEqual(manifest["domain"], load("const").DOMAIN)
        self.assertIn("name", self.read(PACKAGE_DIR.parent.parent / "hacs.json"))

    def test_translations_have_the_same_texts(self):
        def paths(value, prefix=""):
            if not isinstance(value, dict):
                self.assertTrue(value.strip(), prefix)
                return {prefix}
            return set().union(*(paths(v, f"{prefix}.{k}") for k, v in value.items()))

        english = paths(self.read(PACKAGE_DIR / "translations" / "en.json"))
        for language in ("sv", "de"):
            self.assertEqual(paths(self.read(PACKAGE_DIR / "translations" / f"{language}.json")), english, language)

    def test_every_error_has_a_text(self):
        source = (PACKAGE_DIR / "todo.py").read_text(encoding="utf-8")
        table = source.split("ERRORS:")[1].split("\n)\n")[0]
        keys = {part.split('"')[1] for part in table.split("\n") if '"' in part} | {"failed", "changed"}
        self.assertEqual(keys, set(self.read(PACKAGE_DIR / "translations" / "en.json")["exceptions"]))


if __name__ == "__main__":
    unittest.main()
