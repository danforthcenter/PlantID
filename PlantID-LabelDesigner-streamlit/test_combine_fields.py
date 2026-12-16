"""Combining several fields into one ID column, e.g. MN106_HN_p1_r1."""
from pathlib import Path
import unittest

import pandas as pd
from streamlit.testing.v1 import AppTest

from combine_fields import (
    add_fixed_fields, build_combined_dataframe, clean_fixed_fields, clean_parts, rows_with_blank_parts,
)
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


class FixedFieldTests(unittest.TestCase):
    def test_same_value_on_every_row_without_overwriting(self):
        df, added, problems = add_fixed_fields(DATA, [
            {"column": "Comment", "value": "Root_sample"},
            {"column": " Date_sampled ", "value": "2026-01-01"},
            {"column": "Rep", "value": "x"},
            {"column": "", "value": "no name"},
        ])
        self.assertEqual(added, ["Comment", "Date_sampled"])
        self.assertEqual(df["Comment"].tolist(), ["Root_sample", "Root_sample"])
        self.assertEqual(df["Date_sampled"].tolist(), ["2026-01-01", "2026-01-01"])
        self.assertEqual(df["Rep"].tolist(), ["1", ""])
        self.assertEqual(len(problems), 1)
        self.assertEqual(clean_fixed_fields([{"column": "A", "value": None}, "junk"]),
                         [{"column": "A", "value": ""}])


class CombineLayoutTests(unittest.TestCase):
    SETTINGS = {
        "combine_enabled_check": True,
        "combine_column_name_input": "PlantID",
        "combine_delimiter_input": "_",
        "combine_affixes_enabled_check": True,
        "combine_fields": clean_parts(PARTS),
        "fixed_fields": [{"column": "Comment", "value": "Root_sample"}],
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
    SETTINGS_KEYS = ["fixed_fields", "combine_enabled_check", "combine_column_name_input",
                     "combine_delimiter_input", "combine_affixes_enabled_check", "combine_fields"]

    def setUp(self):
        self.app = AppTest.from_file(str(ROOT / "streamlit_app.py"), default_timeout=30)
        self.app.session_state["df"] = DATA.copy()
        self.app.session_state["data_source"] = "test"
        self.app.run()
        self.assertFalse(self.app.exception)

    def open_window(self, button="combine_fields_btn", flag="combine_dialog_open"):
        self.app.button(key=button).click().run()
        self.assertFalse(self.app.exception)
        self.assertTrue(self.app.session_state[flag])

    def done(self, button="combine_done_btn"):
        self.app.button(key=button).click().run()
        self.assertFalse(self.app.exception)

    def test_building_an_id_in_its_window_makes_it_the_code(self):
        app = self.app
        self.open_window()
        app.toggle(key="combine_enabled_check").set_value(True).run()
        app.text_input(key="combine_column_name_input").set_value("PlantID").run()
        multiselect = next(widget for widget in app.multiselect if widget.label == "Fields, in order")
        multiselect.set_value(["Geno", "Treatment", "PlantNumber", "Rep"]).run()
        # Text before and after values is hidden until switched on.
        self.assertFalse(any(box.key == "combine_prefix_Rep" for box in app.text_input))
        app.toggle(key="combine_affixes_enabled_check").set_value(True).run()
        app.text_input(key="combine_prefix_PlantNumber").set_value("p").run()
        app.text_input(key="combine_prefix_Rep").set_value("r").run()
        preview = next(table.value for table in app.dataframe if "PlantID" in table.value.columns)
        self.assertEqual(preview["PlantID"].tolist(), ["MN106_HN_p1_r1", "B73_LN_p2_r"])

        self.done()
        self.assertFalse(app.session_state["combine_dialog_open"])
        self.assertEqual(app.session_state["code_column_select"], "PlantID")
        self.assertTrue(any("MN106_HN_p1_r1" in caption.value for caption in app.caption))
        self.assertTrue(any("1 row has a blank value" in warning.value for warning in app.warning))

        # Turning the extra text off drops it from the ID but keeps it for later.
        self.open_window()
        app.toggle(key="combine_affixes_enabled_check").set_value(False).run()
        self.done()
        self.assertTrue(any("MN106_HN_1_1" in caption.value for caption in app.caption))
        self.assertEqual(app.session_state["combine_fields"][3]["prefix"], "r")

        # Renaming the new column keeps it as the code column.
        self.open_window()
        app.text_input(key="combine_column_name_input").set_value("UID").run()
        self.done()
        self.assertEqual(app.session_state["code_column_select"], "UID")

        layout = read_layout_file(
            build_layout_file({key: app.session_state[key] for key in self.SETTINGS_KEYS}, "x", "y"))[0]
        self.assertEqual(layout["combine_fields"][3], {"column": "Rep", "prefix": "r", "suffix": ""})
        self.assertFalse(layout["combine_affixes_enabled_check"])

        # Switching it off takes the column away again.
        self.open_window()
        app.toggle(key="combine_enabled_check").set_value(False).run()
        self.done()
        self.assertNotEqual(app.session_state["code_column_select"], "UID")

    def test_fields_with_the_same_value_are_added_and_can_be_combined(self):
        app = self.app
        # AppTest cannot type into the table, so set the fields it saves.
        app.session_state["fixed_fields"] = [
            {"column": "Comment", "value": "Root_sample"},
            {"column": "Geno", "value": "overwrite?"},
        ]
        app.run()
        self.assertTrue(any("**Comment** = `Root_sample`" in caption.value for caption in app.caption))
        self.assertTrue(any('"Geno" is already a column' in warning.value for warning in app.warning))

        self.open_window()
        app.toggle(key="combine_enabled_check").set_value(True).run()
        multiselect = next(widget for widget in app.multiselect if widget.label == "Fields, in order")
        self.assertIn("Comment", multiselect.options)
        multiselect.set_value(["Comment", "Geno"]).run()
        self.done()
        self.assertTrue(any("Root_sample_MN106" in caption.value for caption in app.caption))
        self.assertEqual(app.session_state["df"]["Geno"].tolist(), ["MN106", "B73"])

    def test_splitting_a_column_in_its_window(self):
        app = self.app
        app.session_state["df"] = pd.DataFrame({"PlantID": ["Exp1_p1_B73-WW", "Exp1_p2_Mo17-DS"]})
        app.run()
        self.open_window("split_fields_btn", "split_dialog_open")
        app.toggle(key="split_column_enabled_check").set_value(True).run()
        # The default delimiter is shown, not a blank box.
        self.assertEqual(app.text_input(key="split_primary_delimiter_input").value, "_")
        preview = next(table.value for table in app.dataframe if "PlantID_split_3" in table.value.columns)
        self.assertEqual(preview["PlantID_split_3"].tolist(), ["B73-WW", "Mo17-DS"])
        app.toggle(key="split_secondary_enabled_check").set_value(True).run()
        self.done("split_done_btn")
        self.assertFalse(app.session_state["split_dialog_open"])
        self.assertTrue(any("PlantID_split_3_1" in caption.value for caption in app.caption))


if __name__ == "__main__":
    unittest.main()
