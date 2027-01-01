"""Unit tests for Layer 6 mark projection, protected spans, and post-verification guards."""

from __future__ import annotations

import unittest

from pipeline.diacritize import (
    _split_segments,
    apply_locked_function_words,
    apply_post_guard,
    project_marks_onto_original,
    select_ambiguity_only,
)
from pipeline.normalize import normalize_plain


class TestDiacritizeGuards(unittest.TestCase):
    def test_project_marks_preserves_digits_punctuation_and_latin(self) -> None:
        orig = "قال (2 / 192): ذهب احمد الى 464 مدرسة - PDF!"
        raw_catt = "قَالَ ذَهَبَ أَحْمَدُ إِلَى مَدْرَسَةٍ"
        proj, matched, total = project_marks_onto_original(orig, raw_catt)
        self.assertEqual(normalize_plain(proj), normalize_plain(orig))
        self.assertEqual(matched, total)
        self.assertIn("(2 / 192)", proj)
        self.assertIn("464", proj)
        self.assertIn("- PDF!", proj)
        self.assertTrue(proj.startswith("قَالَ"))

    def test_project_marks_respects_existing_author_harakat(self) -> None:
        orig = "كِتَابُ الطالب"
        raw_catt = "كُتُبُ الطَّالِبِ"
        proj, _, _ = project_marks_onto_original(orig, raw_catt, preserve_existing=True)
        self.assertTrue(proj.startswith("كِتَابُ"))
        self.assertEqual(normalize_plain(proj), normalize_plain(orig))

    def test_protected_quran_and_code_never_touched(self) -> None:
        txt = "قال تعالى ﴿قُلْ هُوَ اللَّهُ أَحَدٌ﴾ وراجع `code_var` اليوم."
        segs = _split_segments(txt)
        prot_texts = [s for is_p, s in segs if is_p]
        self.assertEqual(prot_texts, ["﴿قُلْ هُوَ اللَّهُ أَحَدٌ﴾", "`code_var`"])

    def test_post_guard_blocks_lunar_shadda_and_alef_sukun(self) -> None:
        fixed, guards = apply_post_guard("القمر اكتب", "الْقَّمَرُ اْكْتُبْ")
        self.assertGreaterEqual(guards, 2)
        self.assertEqual(normalize_plain(fixed), normalize_plain("القمر اكتب"))
        self.assertNotIn("قَّ", fixed)
        self.assertNotIn("اْ", fixed)

    def test_post_guard_fail_closed_on_letter_mutation(self) -> None:
        orig = "مدرسة"
        bad_mutated = "مَدْرَسَه"
        fixed, guards = apply_post_guard(orig, bad_mutated)
        self.assertEqual(fixed, orig)
        self.assertGreaterEqual(guards, 1)

    def test_locked_function_words_respects_preserve_existing(self) -> None:
        out, locked = apply_locked_function_words("ذهب إلى المدرسة على الدراجة", "ذَهَبَ الَى المَدْرَسَةِ عَلَى الدَّرَّاجَةِ")
        self.assertIn("عَلَى", out)
        self.assertEqual(normalize_plain(out), normalize_plain("ذهب إلى المدرسة على الدراجة"))
        out2, locked2 = apply_locked_function_words("قد ذهب إلى", "قَدْ ذَهَبَ إلَى")
        self.assertGreaterEqual(locked2, 1)
        self.assertIn("إِلَى", out2)

    def test_select_ambiguity_only_vocalizes_homographs(self) -> None:
        orig = "كتب الطالب علم التاريخ ثم ذهب"
        full = "كَتَبَ الطَّالِبُ عِلْمَ التَّارِيخِ ثُمَّ ذَهَبَ"
        sel, amb = select_ambiguity_only(orig, full)
        self.assertEqual(normalize_plain(sel), normalize_plain(orig))
        self.assertIn("علم", amb)
        self.assertIn("كتب", amb)
        self.assertIn("ذهب", amb)
        self.assertIn("عِلْمَ", sel)
        # Unambiguous `التاريخ` should remain unvocalized in selective book mode!
        self.assertIn("التاريخ", sel)


if __name__ == "__main__":
    unittest.main()
