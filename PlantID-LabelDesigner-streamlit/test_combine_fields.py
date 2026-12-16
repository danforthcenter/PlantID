"""Combining several fields into one ID column, e.g. MN106_HN_p1_r1."""
from pathlib import Path
import unittest

import pandas as pd
from streamlit.testing.v1 import AppTest

from combine_fields import (
    add_affixes_to_fields, add_fixed_fields, build_combined_dataframe, clean_fixed_fields, clean_parts, rows_with_blank_parts,
)
from data_loading import export_filename, read_label_csv, table_to_csv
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

    def test_text_before_and_after_goes_into_the_fields(self):
        df = add_affixes_to_fields(DATA, PARTS)
        self.assertEqual(df["PlantNumber"].tolist(), ["p1", "p2"])
        self.assertEqual(df["Rep"].tolist(), ["r1", ""])  # blanks stay blank
        self.assertEqual(df["Geno"].tolist(), ["MN106", "B73"])
        self.assertEqual(DATA["PlantNumber"].tolist(), ["1", "2"])  # original untouched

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


class CsvExportTests(unittest.TestCase):
    def test_csv_reads_back_as_written(self):
        df = pd.DataFrame({"ID": ["00123", "Exp_é"], "Comment": ["Root_sample", ""]})
        csv = table_to_csv(df)
        self.assertTrue(csv.startswith(b"\xef\xbb\xbf"))
        back, error = read_label_csv(csv)
        self.assertIsNone(error)
        self.assertEqual(back.to_dict("list"), df.to_dict("list"))

    def test_filename_follows_the_uploaded_file(self):
        self.assertEqual(export_filename("plants.xlsx", "all_rows"), "plants_all_rows.csv")
        self.assertEqual(export_filename("Example dataset", "ticked_rows"), "Example_dataset_ticked_rows.csv")
        self.assertEqual(export_filename(None, "all_rows"), "labels_all_rows.csv")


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

    def open_window(self, name):
        self.app.button(key=f"{name}_fields_btn").click().run()
        self.assertFalse(self.app.exception)
        self.assertEqual(self.app.session_state["data_dialog"], name)

    def click(self, key):
        self.app.button(key=key).click().run()
        self.assertFalse(self.app.exception)

    def apply(self):
        self.click("dialog_apply_btn")
        self.assertIsNone(self.app.session_state["data_dialog"])

    def fields_multiselect(self):
        return next(widget for widget in self.app.multiselect if widget.label == "Fields, in order")

    def test_building_an_id_waits_for_apply_and_makes_it_the_code(self):
        app = self.app
        self.open_window("combine")
        app.text_input(key="draft_combine_name").set_value("PlantID").run()
        self.fields_multiselect().set_value(["Geno", "Treatment", "PlantNumber", "Rep"]).run()
        # Text before and after values is hidden until switched on.
        self.assertFalse(any(box.key == "draft_prefix_Rep" for box in app.text_input))
        app.toggle(key="draft_combine_affixes").set_value(True).run()
        app.text_input(key="draft_prefix_PlantNumber").set_value("p").run()
        app.text_input(key="draft_prefix_Rep").set_value("r").run()
        preview = next(table.value for table in app.dataframe if "PlantID" in table.value.columns)
        self.assertEqual(preview["PlantID"].tolist(), ["MN106_HN_p1_r1", "B73_LN_p2_r"])
        # Nothing changes in the app until Apply.
        self.assertFalse(app.session_state["combine_enabled_check"])
        self.assertEqual(app.session_state["combine_fields"], [])

        self.apply()
        self.assertEqual(app.session_state["code_column_select"], "PlantID")
        self.assertTrue(any("MN106_HN_p1_r1" in caption.value for caption in app.caption))
        # The text is added to the fields themselves, not just the ID.
        rows = next(table.value for table in app.dataframe if "Print" in table.value.columns)
        self.assertEqual(rows["PlantNumber"].tolist(), ["p1", "p2"])
        self.assertEqual(rows["Rep"].tolist(), ["r1", ""])
        self.assertTrue(any("1 row has a blank value" in warning.value for warning in app.warning))

        # Reopening starts from the applied settings; switching the extra text
        # off drops it from the ID but keeps it for later.
        self.open_window("combine")
        self.assertEqual(app.text_input(key="draft_combine_name").value, "PlantID")
        self.assertEqual(app.text_input(key="draft_prefix_Rep").value, "r")
        app.toggle(key="draft_combine_affixes").set_value(False).run()
        self.apply()
        self.assertTrue(any("MN106_HN_1_1" in caption.value for caption in app.caption))
        rows = next(table.value for table in app.dataframe if "Print" in table.value.columns)
        self.assertEqual(rows["PlantNumber"].tolist(), ["1", "2"])
        self.assertEqual(app.session_state["combine_fields"][3]["prefix"], "r")

        # Renaming the new column keeps it as the code column.
        self.open_window("combine")
        app.text_input(key="draft_combine_name").set_value("UID").run()
        self.apply()
        self.assertEqual(app.session_state["code_column_select"], "UID")

        layout = read_layout_file(
            build_layout_file({key: app.session_state[key] for key in self.SETTINGS_KEYS}, "x", "y"))[0]
        self.assertEqual(layout["combine_fields"][3], {"column": "Rep", "prefix": "r", "suffix": ""})
        self.assertFalse(layout["combine_affixes_enabled_check"])

        self.open_window("combine")
        self.click("dialog_remove_btn")
        self.assertFalse(app.session_state["combine_enabled_check"])
        self.assertNotEqual(app.session_state["code_column_select"], "UID")

    def test_apply_is_blocked_until_the_id_can_be_built(self):
        self.open_window("combine")
        self.assertTrue(self.app.button(key="dialog_apply_btn").disabled)
        self.assertFalse(any(button.key == "dialog_remove_btn" for button in self.app.button))

    def test_fields_with_the_same_value_are_added_on_apply(self):
        app = self.app
        self.open_window("add")
        app.text_input(key="draft_add_name_0").set_value("Comment").run()
        app.text_input(key="draft_add_value_0").set_value("Root_sample").run()
        self.click("add_field_row_btn")
        app.text_input(key="draft_add_name_1").set_value("Geno").run()
        self.assertTrue(any('"Geno" is already a column' in warning.value for warning in app.warning))
        self.click("add_field_row_btn")
        app.text_input(key="draft_add_name_2").set_value("Date_sampled").run()
        app.text_input(key="draft_add_value_2").set_value("2026-01-01").run()
        self.click("add_field_remove_btn_1")
        self.assertEqual(app.session_state["fixed_fields"], [])
        self.apply()
        self.assertEqual(app.session_state["fixed_fields"], [
            {"column": "Comment", "value": "Root_sample"},
            {"column": "Date_sampled", "value": "2026-01-01"},
        ])
        self.assertTrue(any("**Comment** = `Root_sample`" in caption.value for caption in app.caption))

        # New fields can be combined into the ID.
        self.open_window("combine")
        self.assertIn("Comment", self.fields_multiselect().options)
        self.fields_multiselect().set_value(["Comment", "Geno"]).run()
        self.apply()
        self.assertTrue(any("Root_sample_MN106" in caption.value for caption in app.caption))
        self.assertEqual(app.session_state["df"]["Geno"].tolist(), ["MN106", "B73"])

        # Reopening shows the applied fields; removing one and applying takes it away.
        self.open_window("add")
        self.assertEqual(app.text_input(key="draft_add_value_1").value, "2026-01-01")
        self.click("add_field_remove_btn_1")
        self.apply()
        self.assertEqual([row["column"] for row in app.session_state["fixed_fields"]], ["Comment"])

    def test_data_can_be_downloaded_with_new_columns(self):
        app = self.app
        self.open_window("add")
        app.text_input(key="draft_add_name_0").set_value("Comment").run()
        app.text_input(key="draft_add_value_0").set_value("Root_sample").run()
        self.apply()
        self.assertTrue(any("Includes the new columns Comment" in caption.value for caption in app.caption))
        labels = [button.proto.label for button in app.get("download_button")]
        self.assertIn("All rows (2)", labels)
        self.assertIn("Ticked rows (2)", labels)

    def test_splitting_a_column_waits_for_apply(self):
        app = self.app
        app.session_state["df"] = pd.DataFrame({"PlantID": ["Exp1_p1_B73-WW", "Exp1_p2_Mo17-DS"]})
        app.run()
        self.open_window("split")
        # The default delimiter is shown, not a blank box.
        self.assertEqual(app.text_input(key="draft_split_delimiter").value, "_")
        preview = next(table.value for table in app.dataframe if "PlantID_split_3" in table.value.columns)
        self.assertEqual(preview["PlantID_split_3"].tolist(), ["B73-WW", "Mo17-DS"])
        app.toggle(key="draft_split_second_enabled").set_value(True).run()
        self.assertEqual(app.text_input(key="draft_split_second_delimiter").value, "-")
        self.assertFalse(app.session_state["split_column_enabled_check"])
        self.apply()
        self.assertTrue(app.session_state["split_column_enabled_check"])
        self.assertTrue(any("PlantID_split_3_1" in caption.value for caption in app.caption))

        self.open_window("split")
        self.click("dialog_remove_btn")
        self.assertFalse(app.session_state["split_column_enabled_check"])


if __name__ == "__main__":
    unittest.main()
