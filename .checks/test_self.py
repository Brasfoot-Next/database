"""Unit tests (golden cases) for the normalizer, fuzzy matcher, and generic detectors themselves."""

from __future__ import annotations

import unittest

from loader import (
    is_fuzzy_name_variant,
    is_generic_coach,
    is_generic_stadium,
    levenshtein,
    normalize_name,
    same_pos_group,
)


class TestDetectorsSelf(unittest.TestCase):
    def test_normalize_handles_extended_latin(self) -> None:
        self.assertEqual(normalize_name("Przemysław Wiśniewski"), "przemyslaw wisniewski")
        self.assertEqual(normalize_name("Przemyslaw Wisniewski"), "przemyslaw wisniewski")
        self.assertEqual(normalize_name("Ørjan Nyland"), "orjan nyland")
        self.assertEqual(normalize_name("Pascal Groß"), "pascal gross")
        self.assertEqual(normalize_name("Đorđe Petrović"), "dorde petrovic")
        self.assertEqual(normalize_name("İlkay Gündoğan"), "ilkay gundogan")
        self.assertEqual(normalize_name("Gonzálo Torres"), normalize_name("Gonzalo Torres"))

    def test_fuzzy_matcher_true_positives(self) -> None:
        positives = [
            ("Manuel Obón", "Manu Obón"),
            ("Rafa Bauza", "Rafel Bauzà"),
            ("Mathías Lugo", "Matías Lugo"),
            ("Montasser Lahtimi", "Montassir Lahtimi"),
            ("Mohammed El Fakih", "Mohammad El Fakih"),
            ("Carlos Coronel", "Carlos Miguel Coronel"),
            ("Juan Fedorco", "Juan Manuel Fedorco"),
            ("J. Silva", "João Silva"),
        ]
        for a, b in positives:
            with self.subTest(a=a, b=b):
                self.assertTrue(is_fuzzy_name_variant(normalize_name(a), normalize_name(b)))

    def test_fuzzy_matcher_hard_negatives(self) -> None:
        negatives = [
            ("Luan Freitas", "Lucas Freitas"),
            ("Owen Bailey", "Odin Bailey"),
            ("Juan Pablo Álvarez", "Julian Alvarez"),
            ("João Victor", "Jean Victor"),
            ("Kim Ju-sung", "Kim Min-sung"),
            ("Pape Yatma Diop", "Pape Demba Diop"),
            ("Bruno Henrique", "Bruno Henrique"),  # exact matches are handled by Pass 1/2
        ]
        for a, b in negatives:
            with self.subTest(a=a, b=b):
                self.assertFalse(is_fuzzy_name_variant(normalize_name(a), normalize_name(b)))

    def test_generic_coach_detector(self) -> None:
        for bad in [
            "",
            "Interino",
            "Vacant",
            "Mark Otten (a.i.)",
            "Louis Longridge (interim player/manager)",
            "[Mwenya Chipepo] (current)",
            "Sem técnico",
        ]:
            self.assertIsNotNone(is_generic_coach(bad), f"expected {bad!r} to be flagged")
        for good in ["Abel Ferreira", "Filipe Luís", "Tite", "Pep Guardiola", "Carlo Ancelotti"]:
            self.assertIsNone(is_generic_coach(good), f"expected {good!r} to be accepted")

    def test_generic_stadium_detector(self) -> None:
        for bad in ["", "Estádio Municipal", "Municipal", "Stadium", "Arena", "TBD", "[[Maracanã]]"]:
            self.assertIsNotNone(is_generic_stadium(bad), f"expected {bad!r} to be flagged")
        for good in ["Maracanã", "bet365 Stadium", "Stadionul Municipal Sibiu", "Arena MRV"]:
            self.assertIsNone(is_generic_stadium(good), f"expected {good!r} to be accepted")

    def test_helpers(self) -> None:
        self.assertEqual(levenshtein("kitten", "sitting"), 3)
        self.assertTrue(same_pos_group("CB", "FB"))
        self.assertTrue(same_pos_group("MF", "MF"))
        self.assertFalse(same_pos_group("GK", "FW"))


if __name__ == "__main__":
    unittest.main()
