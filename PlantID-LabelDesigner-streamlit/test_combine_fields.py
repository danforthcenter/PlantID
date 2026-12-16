"""Combining several fields into one ID column, e.g. MN106_HN_p1_r1."""
from pathlib import Path
import unittest

import pandas as pd
from streamlit.testing.v1 import AppTest

from combine_fields import build_combined_dataframe, clean_parts, rows_with_blank_parts
from layout_schema import build_layout_file, read_layout_file, referenced_columns

ROOT = Path(__file__).resolve().parent

DATA = pd.DataFrame({
    "Geno": ["MN106", "B73"],
    "Treatment": ["HN", "LN"],
    "PlantNumber": ["1", "2"],
    "Rep": ["1", ""],
})
PARTS = [
    {"column": "Geno"},
    {"column": "Treatment"},
    {"column": "PlantNumber", "prefix": "p"},
    {"column": "Rep", "prefix": "r"},
]


class CombineLogicTests(unittest.TestCase):
    def test_fields_join_in_order_with_prefixes(self):
        df, column, error = build_combined_dataframe(DATA, True, "PlantID", PARTS, "_")
        self.assertIsNone(error)
        self.assertEqual(column, "PlantID")
        self.assertEqual(df.columns[0], "PlantID")
        self.assertEqual(df["PlantID"].tolist(), ["MN106_HN_p1_r1", "B73_LN_p2_r"])
        self.assertEqual(rows_with_blank_parts(df, PARTS), 1)

    def test_order_delimiter_and_suffix_are_the_users_choice(self):
        parts = [{"column": "Rep", "suffix": "R"}, {"column": "Geno"}]
        df, _, _ = build_combined_dataframe(DATA, True, "ID", parts, "-")
        self.assertEqual(df["ID"].tolist()[0], "1R-MN106")
        df, _, _ = build_combined_dataframe(DATA, True, "ID", parts, "")
        self.assertEqual(df["ID"].tolist()[0], "1RMN106")

    def test_nothing_is_added_when_off_or_incomplete(self):
        for enabled, name, parts in ((False, "ID", PARTS), (True, "", PARTS),
                                     (True, "ID", []), (True, "Geno", PARTS),
                                     (True, "ID", [{"column": "Missing"}])):
            df, column, _ = build_combined_dataframe(DATA, enabled, name, parts, "_")
            self.assertIsNone(column)
            self.assertEqual(df.columns.tolist(), DATA.columns.tolist())
        self.assertIn("already has a column",
                      build_combined_dataframe(DATA, True, "Geno", PARTS, "_")[2])

    def test_malformed_parts_are_dropped(self):
        self.assertEqual(clean_parts(["Geno", {"column": 3}, None, {"column": "Rep", "prefix": None}]),
                         [{"column": "Geno", "prefix": "", "suffix": ""},
                          {"column": "Rep", "prefix": "", "suffix": ""}])
        self.assertEqual(clean_parts("Geno"), [])


class CombineLayoutTests(unittest.TestCase):
    SETTINGS = {
        "combine_enabled_check": True,
        "combine_column_name_input": "PlantID",
        "combine_delimiter_input": "_",
        "combine_fields": clean_parts(PARTS),
    }

    def test_layout_round_trip(self):
        layout = build_layout_file(self.SETTINGS, "PlantID Label Designer", "test")
        combine = layout["layout"]["data"]["combine"]
        self.assertEqual(combine["column_name"], "PlantID")
        self.assertEqual(combine["fields"][2], {"column": "PlantNumber", "prefix": "p", "suffix": ""})
        settings = read_layout_file(layout)[0]
        for key, value in self.SETTINGS.items():
            self.assertEqual(settings[key], value)

    def test_combined_fields_are_checked_against_the_data(self):
        self.assertIn(("fields combined into an ID", "Rep"), referenced_columns(self.SETTINGS))
        off = {**self.SETTINGS, "combine_enabled_check": False}
        self.assertNotIn("Rep", [column for _, column in referenced_columns(off)])


class CombineAppTests(unittest.TestCase):
    def setUp(self):
        self.app = AppTest.from_file(str(ROOT / "streamlit_app.py"), default_timeout=30)
        self.app.session_state["df"] = DATA.copy()
        self.app.session_state["data_source"] = "test"
        self.app.run()
        self.assertFalse(self.app.exception)

    def test_building_an_id_in_the_sidebar_makes_it_the_code(self):
        app = self.app
        app.checkbox(key="combine_enabled_check").check().run()
        app.text_input(key="combine_column_name_input").set_value("PlantID").run()
        multiselect = next(widget for widget in app.multiselect if widget.label == "Fields, in order")
        multiselect.set_value(["Geno", "Treatment", "PlantNumber", "Rep"]).run()
        app.text_input(key="combine_prefix_PlantNumber").set_value("p").run()
        app.text_input(key="combine_prefix_Rep").set_value("r").run()
        self.assertFalse(app.exception)

        self.assertEqual(app.session_state["code_column_select"], "PlantID")
        self.assertTrue(any("MN106_HN_p1_r1" in caption.value for caption in app.caption))
        self.assertTrue(any("1 row has a blank value" in warning.value for warning in app.warning))

        # Renaming the new column keeps it as the code column.
        app.text_input(key="combine_column_name_input").set_value("UID").run()
        self.assertEqual(app.session_state["code_column_select"], "UID")

        layout = read_layout_file(
            build_layout_file({key: app.session_state[key] for key in self.SETTINGS_KEYS}, "x", "y"))[0]
        self.assertEqual(layout["combine_fields"][3], {"column": "Rep", "prefix": "r", "suffix": ""})

    SETTINGS_KEYS = ["combine_enabled_check", "combine_column_name_input",
                     "combine_delimiter_input", "combine_fields"]


if __name__ == "__main__":
    unittest.main()
