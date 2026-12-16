import streamlit as st
import pandas as pd
import io
import os
import json
import hashlib
import pypdfium2 as pdfium

from fractions import Fraction
from row_selection import apply_print_edits, build_selection_table, ticked_rows
from data_loading import export_filename, read_label_csv, read_label_table, table_to_csv
from combine_fields import (
    DEFAULT_COMBINED_COLUMN, add_affixes_to_fields, add_fixed_fields, build_combined_dataframe, clean_fixed_fields,
    clean_parts, rows_with_blank_parts,
)
from layout_schema import (
    LABEL_PRINTER_PAGE_FORMAT,
    LABEL_SIZE_CUSTOM,
    LABEL_SIZE_PRESET,
    PRINTER_TYPE_LABEL,
    PRINTER_TYPE_SHEET,
    SCHEMA_VERSION,
    SHEET_SETUP_CUSTOM,
    SHEET_SETUP_PRESET,
    build_layout_file,
    read_layout_file,
    referenced_columns,
)

from reportlab.lib.pagesizes import mm, A4, letter
from reportlab.pdfgen import canvas
from reportlab.lib import colors
from reportlab.graphics.barcode import qr
from reportlab.graphics import renderPDF
from reportlab.graphics.shapes import Drawing
from reportlab.pdfbase.pdfmetrics import stringWidth
from barcodes import (
    DEFAULT_PRINTER_DPI, PRINTER_DPI_OPTIONS, barcode_width_mm, draw_code128, reliable_bar_mm,
)
from code_checks import code_problems, draw_code_placeholder
from wrap_tags import QR_ERROR_CORRECTION, WRAP_DEFAULTS, wrap_config, wrap_layout_error, clip_region, draw_tear_off

from label_presets import (
    GEMPLERS_SHEET_NAME,
    GEMPLERS_SOURCE,
    CUSTOM_SHEET_PRESET,
    LABEL_PRESETS,
    label_preset_matches,
    label_preset_table_row,
    SHEET_STOCK_PRESET_BY_NAME,
    SHEET_STOCK_PRESETS,
    UNIT_INCH_DECIMAL,
    UNIT_INCH_FRACTIONAL,
    UNIT_MM,
)

# ======================================================
# Session state for dataset
# ======================================================
if "df" not in st.session_state:
    st.session_state.df = None
if "data_source" not in st.session_state:
    st.session_state.data_source = None
if "loaded_template_metadata" not in st.session_state:
    st.session_state.loaded_template_metadata = None
if "layout_widget_generation" not in st.session_state:
    st.session_state.layout_widget_generation = 0

APP_NAME = "PlantID Label Designer"
APP_VERSION = "1.0.0"
CITATION = (
    "Griffiths, M. and Murphy, K. M. PlantID: A Flexible Unique Identifier Framework for "
    "Plant Phenotyping. International Journal of Phenomics 2027, 1, 1. "
    "https://doi.org/10.3390/ijp1010001"
)
TEMPLATE_VERSION = SCHEMA_VERSION

PRINTER_TYPE_OPTIONS = [PRINTER_TYPE_SHEET, PRINTER_TYPE_LABEL]
SHEET_SETUP_OPTIONS = [SHEET_SETUP_PRESET, SHEET_SETUP_CUSTOM]
SHEET_PAGE_FORMAT_OPTIONS = ["A4", "A4 Landscape", "Letter", "Letter Landscape"]
LABEL_SIZE_MODE_OPTIONS = [LABEL_SIZE_CUSTOM, LABEL_SIZE_PRESET]
FILTER_MATCH_ALL = "Match all filters"
FILTER_MATCH_ANY = "Match any filter"
FILTER_MATCH_OPTIONS = [FILTER_MATCH_ALL, FILTER_MATCH_ANY]
FILTER_OPERATOR_OPTIONS = ["Contains", "Does not contain", "Equals", "Is blank", "Is not blank"]

ADVANCED_KEYS = [
    "show_border_check", "qr_left_offset_slider", "col_name_width_ratio_slider",
    "highlight_padding_slider", "sidebar_factor_slider",
]

HIGHLIGHT_COLOR_OPTIONS = ["Black", "White"]
HIGHLIGHT_COLOR_MAP = {
    "Black": colors.black,
    "White": colors.white,
}

TEMPLATE_DEFAULTS = {
    **WRAP_DEFAULTS,
    "split_column_enabled_check": False,
    "split_column_select": None,
    "split_primary_delimiter_input": "_",
    "split_secondary_enabled_check": False,
    "split_secondary_delimiter_input": "-",
    "combine_enabled_check": False,
    "combine_column_name_input": DEFAULT_COMBINED_COLUMN,
    "combine_delimiter_input": "_",
    "combine_affixes_enabled_check": False,
    "combine_fields": [],
    "fixed_fields": [],
    "visible_columns_multiselect": [],
    "rename_columns_check": False,
    "column_label_overrides": {},
    "label_size_mode_select": LABEL_SIZE_CUSTOM,
    "units_select": "Metric (mm)",
    "preset_select": "Custom",
    "last_label_preset_name": "Zebra Z-Select 4000D 10010043",
    "label_width_mm_slider": 70,
    "label_height_mm_slider": 35,
    "label_width_in_slider": 2.75,
    "label_height_in_slider": 1.37,
    "add_code_check": True,
    "code_type_select": "QR",
    "code_column_select": None,
    "code_position_select": "Left",
    "qr_size_slider": 18,
    "printer_dpi_select": DEFAULT_PRINTER_DPI,
    "barcode_height_slider": 10,
    "barcode_text_position_select": "Above and below barcode",
    "barcode_above_columns_multiselect": [],
    "qr_left_offset_slider": 2,
    "show_column_names_check": True,
    "row_height_factor_slider": 0.9,
    "text_left_offset_slider": 0,
    "label_font_select": "Helvetica",
    "label_font_size_slider": 7,
    "highlight_column_select": "None",
    "highlight_color_select": "Black",
    "highlight_padding_slider": 2,
    "side_highlight_check": False,
    "sidebar_factor_slider": 0.1,
    "show_border_check": True,
    "label_padding_slider": 4,
    "col_name_width_ratio_slider": 35,
    "printer_type_select": PRINTER_TYPE_LABEL,
    "sheet_setup_select": SHEET_SETUP_CUSTOM,
    "sheet_preset_select": "Custom sheet spacing",
    "page_format_select": LABEL_PRINTER_PAGE_FORMAT,
    "page_margin_top_mm_input": 5.0,
    "page_margin_right_mm_input": 5.0,
    "page_margin_bottom_mm_input": 5.0,
    "page_margin_left_mm_input": 5.0,
    "label_gap_horizontal_mm_input": 2.0,
    "label_gap_vertical_mm_input": 2.0,
    "row_range_enabled_check": False,
    "row_range_start_input": 1,
    "row_range_end_input": 1,
    "filter_enabled_check": False,
    "filter_count_input": 1,
    "filter_match_mode_select": FILTER_MATCH_ALL,
    "sheet_start_slot_input": 1,
}
# Split, add and combine windows edit drafts (keys starting draft_) that only
# Apply copies to the real settings.
DRAFT_PREFIX = "draft_"
DATA_DIALOG_KEY = "data_dialog"
EDIT_COLUMNS_HELP = """
**Split column**: break a column into parts at a delimiter, e.g.
`Exp1_p301_B73` into `Exp1`, `p301`, `B73`.

**Add fields**: add columns with one value on every row, e.g.
`Comment` = `Root_sample`.

**Combine to ID**: join columns in your order with a delimiter, e.g.
`Geno`, `Treatment`, `PlantNumber` into `MN106_HN_p1`, optionally with text
such as `p` before a value, which is also added to that field. It becomes
the code column.

Nothing changes until you click **Apply**. Your file is not changed; download
the new columns under **Filter & Select Rows**.
"""
PREFERRED_SPLIT_COLUMNS = ["PlantID", "Plant_ID", "UID", "ID"]
PREFERRED_CODE_COLUMNS = ["PlantID", "Plant_ID", "UID", "ID", "Barcode"]
EXAMPLE_CSV_FILENAME = "PV1_metadata.csv"
START_DATA_UPLOAD = "Upload a file"
START_DATA_EXAMPLE = "Use the example dataset"
START_LAYOUT_DEFAULT = "Start from defaults"
START_LAYOUT_UPLOAD = "Load a saved layout"
EXAMPLE_LAYOUTS = {
    "Label printer example": "example_layout.json",
    "Sheet printer example": "example_sheet_layout.json",
}


def clear_layout_settings_state():
    for key, default in TEMPLATE_DEFAULTS.items():
        if isinstance(default, dict):
            value = dict(default)
        elif isinstance(default, list):
            value = list(default)
        else:
            value = default
        st.session_state[key] = value
        if f"{key}__slider" in st.session_state:
            st.session_state[f"{key}__slider"] = value
        if f"{key}__input" in st.session_state:
            st.session_state[f"{key}__input"] = value

    st.session_state["loaded_template_metadata"] = None
    for key in list(st.session_state.keys()):
        if str(key).startswith("column_label_override_"):
            st.session_state[key] = ""
        elif str(key).startswith("column_label_hide_"):
            st.session_state[key] = False
        elif str(key).startswith(DRAFT_PREFIX):
            del st.session_state[key]
    st.session_state[DATA_DIALOG_KEY] = None
    st.session_state.pop("_combine_last_column", None)
    st.session_state.pop("_combine_claim_code", None)


def clear_layout_settings_state_if_requested():
    if st.session_state.pop("_clear_layout_settings_on_next_run", False):
        clear_layout_settings_state()


def build_template_payload(label_width_mm=None, label_height_mm=None):
    settings = {
        key: st.session_state.get(key, default)
        for key, default in TEMPLATE_DEFAULTS.items()
    }
    if label_width_mm is not None and label_height_mm is not None:
        width_mm = float(label_width_mm)
        height_mm = float(label_height_mm)
        settings["preset_select"] = "Custom"
        settings["label_width_mm_slider"] = round(width_mm, 2)
        settings["label_height_mm_slider"] = round(height_mm, 2)
        settings["label_width_in_slider"] = round(width_mm / 25.4, 3)
        settings["label_height_in_slider"] = round(height_mm / 25.4, 3)
    return build_layout_file(settings, APP_NAME, APP_VERSION)


def apply_template_payload(parsed, filename="template.json", fill_missing_defaults=False):
    settings, schema_version, error = read_layout_file(parsed)
    if error:
        return None, error

    applied = {}
    for key in TEMPLATE_DEFAULTS:
        if key in settings:
            applied[key] = settings[key]
        elif fill_missing_defaults:
            applied[key] = TEMPLATE_DEFAULTS[key]

    if not applied:
        return None, "No supported settings were found in the template."

    clear_layout_settings_state()

    for key, value in applied.items():
        st.session_state[key] = value

    st.session_state.layout_widget_generation = st.session_state.get("layout_widget_generation", 0) + 1

    if "add_code_check" not in applied:
        st.session_state["add_code_check"] = (
            st.session_state.get("code_type_select") != "None"
        )

    sheet_preset_name = st.session_state.get("sheet_preset_select")
    page_format_name = st.session_state.get("page_format_select")
    if "printer_type_select" not in applied:
        st.session_state["printer_type_select"] = (
            PRINTER_TYPE_SHEET
            if sheet_preset_name in SHEET_STOCK_PRESET_BY_NAME
            or page_format_name in SHEET_PAGE_FORMAT_OPTIONS
            else PRINTER_TYPE_LABEL
        )
    if "sheet_setup_select" not in applied:
        st.session_state["sheet_setup_select"] = (
            SHEET_SETUP_PRESET
            if sheet_preset_name in SHEET_STOCK_PRESET_BY_NAME
            else SHEET_SETUP_CUSTOM
        )
    if "label_size_mode_select" not in applied:
        st.session_state["label_size_mode_select"] = (
            LABEL_SIZE_CUSTOM
            if st.session_state.get("preset_select") == "Custom"
            else LABEL_SIZE_PRESET
        )

    st.session_state["loaded_template_metadata"] = {
        "filename": filename,
        "app_name": parsed.get("app", APP_NAME),
        "app_version": parsed.get("app_version", "Not recorded"),
        "template_version": schema_version,
        "columns": referenced_columns(settings),
    }

    for key in list(st.session_state.keys()):
        if str(key).startswith(("column_label_override_", "column_label_hide_")):
            del st.session_state[key]

    if isinstance(st.session_state.get("column_label_overrides"), dict):
        for column, label in st.session_state["column_label_overrides"].items():
            st.session_state[f"column_label_override_{column}"] = label
            st.session_state[f"column_label_hide_{column}"] = label == ""

    if "label_width_mm_slider" in applied and "label_height_mm_slider" in applied:
        try:
            w_mm = float(applied["label_width_mm_slider"])
            h_mm = float(applied["label_height_mm_slider"])
            st.session_state["label_width_in_slider"] = round(w_mm / 25.4, 3)
            st.session_state["label_height_in_slider"] = round(h_mm / 25.4, 3)
            st.session_state["preset_select"] = "Custom"
        except Exception:
            pass
    elif "label_width_in_slider" in applied and "label_height_in_slider" in applied:
        try:
            w_in = float(applied["label_width_in_slider"])
            h_in = float(applied["label_height_in_slider"])
            st.session_state["label_width_mm_slider"] = round(w_in * 25.4, 2)
            st.session_state["label_height_mm_slider"] = round(h_in * 25.4, 2)
            st.session_state["preset_select"] = "Custom"
        except Exception:
            pass

    return applied, None


def load_template_payload(uploaded_file):
    if uploaded_file is None:
        return None, "No file selected."
    try:
        raw = uploaded_file.getvalue()
        parsed = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        return None, f"Could not read template file: {exc}"

    return apply_template_payload(
        parsed,
        filename=getattr(uploaded_file, "name", "template.json"),
    )


def load_example_template(filename):
    example_layout_path = os.path.join(os.path.dirname(__file__), filename)
    if not os.path.exists(example_layout_path):
        return None, f"Could not find example layout: {filename}"
    try:
        with open(example_layout_path, "r") as layout_file:
            parsed = json.load(layout_file)
    except Exception as exc:
        return None, f"Could not read example layout {filename}: {exc}"

    return apply_template_payload(
        parsed,
        filename=filename,
        fill_missing_defaults=True,
    )


def render_version_footer():
    st.divider()
    loaded_template = st.session_state.get("loaded_template_metadata")
    footer_text = f"{APP_NAME} v{APP_VERSION} | Layout schema v{TEMPLATE_VERSION}"

    st.caption(footer_text)
    st.caption(
        "Source code and documentation: [github.com/danforthcenter/PlantID](https://github.com/danforthcenter/PlantID) "
        "— can be run locally if downloaded."
    )
    st.caption(f"If you use PlantID in your research, please cite: {CITATION}")

    if not loaded_template:
        return

    st.caption(
        f"Loaded layout: {loaded_template.get('filename', 'template.json')} "
        f"(saved with {loaded_template.get('app_name', APP_NAME)} "
        f"v{loaded_template.get('app_version', 'Not recorded')}, "
        f"layout schema v{loaded_template.get('template_version', 'Not recorded')})"
    )

    version_notes = []
    loaded_template_version = loaded_template.get("template_version")
    if isinstance(loaded_template_version, int) and loaded_template_version > TEMPLATE_VERSION:
        version_notes.append(
            "The loaded layout uses a newer schema than this app, so some settings may not load. "
            "Update the app to use it fully."
        )
    elif isinstance(loaded_template_version, int) and loaded_template_version < TEMPLATE_VERSION:
        version_notes.append(
            f"The loaded layout was converted from schema v{loaded_template_version}. "
            "Save it again to update the file."
        )
    if version_notes:
        st.caption("Version note: " + " ".join(version_notes))


def set_rows_ticked(indexes, ticked):
    unticked = set(st.session_state.get("print_unticked_rows", set()))
    st.session_state["print_unticked_rows"] = unticked - set(indexes) if ticked else unticked | set(indexes)
    st.session_state["print_editor_version"] = st.session_state.get("print_editor_version", 0) + 1


def record_print_edits(editor_key, shown_rows, print_column):
    st.session_state["print_unticked_rows"] = apply_print_edits(
        st.session_state.get("print_unticked_rows", set()), shown_rows,
        st.session_state[editor_key]["edited_rows"], print_column)


def default_barcode_text_position():
    """Switching to a barcode starts with fields above and below it."""
    if st.session_state.get("code_type_select") == "Barcode":
        st.session_state["barcode_text_position_select"] = TEMPLATE_DEFAULTS["barcode_text_position_select"]


def ensure_choice(key, options, default):
    if key not in st.session_state:
        st.session_state[key] = default
    if st.session_state[key] not in options:
        st.session_state[key] = default


def ensure_int_range(key, default, min_value, max_value):
    try:
        value = int(st.session_state.get(key, default))
    except Exception:
        value = default
    st.session_state[key] = max(min_value, min(max_value, value))


def ensure_float_range(key, default, min_value, max_value):
    try:
        value = float(st.session_state.get(key, default))
    except Exception:
        value = default
    st.session_state[key] = max(min_value, min(max_value, value))


def ensure_bool(key, default):
    st.session_state[key] = bool(st.session_state.get(key, default))


def ensure_text_value(key, default):
    if key not in st.session_state or st.session_state[key] is None:
        st.session_state[key] = default


def ensure_dict_value(key, default):
    if key not in st.session_state or not isinstance(st.session_state[key], dict):
        st.session_state[key] = dict(default)


def ensure_multiselect_choices(key, options, default):
    if key not in st.session_state:
        st.session_state[key] = default
    st.session_state[key] = [
        value for value in st.session_state[key] if value in options
    ]
    if not st.session_state[key]:
        st.session_state[key] = default


def layout_widget_key(key):
    return f"{key}__layout_{st.session_state.get('layout_widget_generation', 0)}"


def seed_layout_widget(key, default=None):
    widget_key = layout_widget_key(key)
    if widget_key not in st.session_state:
        st.session_state[widget_key] = st.session_state.get(key, default)
    return widget_key


def sync_layout_widget(key):
    # Explicitly send canonical settings to existing browser controls. Deleting
    # their state only changes the default; the browser can send its old value
    # back on the next edit and restore the previous sheet preset.
    widget_key = layout_widget_key(key)
    st.session_state[widget_key] = st.session_state[key]
    return widget_key


def sync_layout_widget_value(key, widget_key):
    st.session_state[key] = st.session_state[widget_key]


def sync_label_size_mode_widget(widget_key):
    sync_layout_widget_value("label_size_mode_select", widget_key)
    sync_label_size_mode()


def configure_wrap_preset(sheet_name):
    # Only apply stock defaults on an explicit preset change, never on reruns.
    st.session_state["wrap_enabled_check"] = sheet_name == GEMPLERS_SHEET_NAME
    if sheet_name == GEMPLERS_SHEET_NAME:
        st.session_state["wrap_leader_mm_input"] = 101.6
        st.session_state["wrap_tear_width_mm_input"] = 57.15


def sync_sheet_stock_widget(widget_key):
    sync_layout_widget_value("sheet_preset_select", widget_key)
    configure_wrap_preset(st.session_state["sheet_preset_select"])


def sync_preset_table_selection(widget_key, options, preset_lookup):
    rows = st.session_state.get(widget_key, {}).get("selection", {}).get("rows", [])
    if not rows or not 0 <= rows[0] < len(options):
        return
    st.session_state["preset_select"] = options[rows[0]]
    st.session_state["preset_browser_open"] = False
    sync_sheet_preset_from_label_preset(preset_lookup)



def normalize_export_state():
    sheet_preset_name = st.session_state.get("sheet_preset_select")
    page_format_name = st.session_state.get("page_format_select")

    if "printer_type_select" not in st.session_state:
        st.session_state["printer_type_select"] = (
            PRINTER_TYPE_SHEET
            if sheet_preset_name in SHEET_STOCK_PRESET_BY_NAME
            or page_format_name in SHEET_PAGE_FORMAT_OPTIONS
            else PRINTER_TYPE_LABEL
        )
    ensure_choice("printer_type_select", PRINTER_TYPE_OPTIONS, PRINTER_TYPE_LABEL)

    if "sheet_setup_select" not in st.session_state:
        st.session_state["sheet_setup_select"] = (
            SHEET_SETUP_PRESET
            if sheet_preset_name in SHEET_STOCK_PRESET_BY_NAME
            else SHEET_SETUP_CUSTOM
        )
    ensure_choice("sheet_setup_select", SHEET_SETUP_OPTIONS, SHEET_SETUP_CUSTOM)

    if st.session_state["printer_type_select"] == PRINTER_TYPE_LABEL:
        st.session_state["page_format_select"] = LABEL_PRINTER_PAGE_FORMAT
        return

    if st.session_state["sheet_setup_select"] == SHEET_SETUP_PRESET:
        sheet_preset_options = [preset["name"] for preset in SHEET_STOCK_PRESETS]
        ensure_choice("sheet_preset_select", sheet_preset_options, sheet_preset_options[0])
    elif page_format_name == LABEL_PRINTER_PAGE_FORMAT:
        st.session_state["page_format_select"] = "Letter"


INCH_SLIDER_MIN = 0.25
INCH_SLIDER_MAX = 8.0


def format_fractional_inches(value_in, max_denominator=16):
    whole = int(value_in)
    frac = Fraction(value_in - whole).limit_denominator(max_denominator)
    if frac == 1:
        whole += 1
        frac = Fraction(0)
    if frac.numerator == 0:
        return str(whole)
    if whole == 0:
        return f"{frac.numerator}/{frac.denominator}"
    return f"{whole} {frac.numerator}/{frac.denominator}"


def format_inches_text(value_in):
    value_in = float(value_in)
    frac = Fraction(value_in).limit_denominator(64)
    if abs(float(frac) - value_in) < 1e-6:
        return format_fractional_inches(value_in, max_denominator=64)
    return f"{value_in:g}"


def format_label_preset_option(name, display_w_mm, display_h_mm, units_mode):
    if units_mode == UNIT_MM:
        return f"{name} ({display_w_mm} × {display_h_mm} mm)"
    w_in, h_in = display_w_mm / 25.4, display_h_mm / 25.4
    if units_mode == UNIT_INCH_FRACTIONAL:
        return f"{name} ({format_fractional_inches(w_in)} × {format_fractional_inches(h_in)} inches)"
    return f"{name} ({w_in:.3f} × {h_in:.3f} inches)"


def parse_inches_text(text):
    if text is None:
        return None
    text = str(text).strip()
    if not text:
        return None
    try:
        parts = text.split()
        if len(parts) == 2 and "/" in parts[1]:
            numerator, denominator = parts[1].split("/")
            return float(parts[0]) + float(numerator) / float(denominator)
        if len(parts) == 1 and "/" in text:
            numerator, denominator = text.split("/")
            return float(numerator) / float(denominator)
        if len(parts) == 1:
            return float(text)
    except (ValueError, ZeroDivisionError):
        return None
    return None


def apply_label_size_to_state(width_mm, height_mm, preset_option=None):
    st.session_state["preset_select"] = preset_option or "Custom"
    st.session_state["label_size_mode_select"] = LABEL_SIZE_PRESET if preset_option else LABEL_SIZE_CUSTOM
    st.session_state["label_width_mm_slider"] = round(width_mm, 2)
    st.session_state["label_height_mm_slider"] = round(height_mm, 2)
    st.session_state["label_width_in_slider"] = round(width_mm / 25.4, 4)
    st.session_state["label_height_in_slider"] = round(height_mm / 25.4, 4)


def find_label_preset_for_label_size(width_mm, height_mm, preferred_sheet_name=None, tolerance=0.01):
    if preferred_sheet_name:
        for preset in LABEL_PRESETS:
            _, _, _, preset_width_mm, preset_height_mm = preset[:5]
            preset_sheet_name = preset[5] if len(preset) > 5 else None
            width_matches = abs(preset_width_mm - width_mm) <= tolerance
            height_matches = abs(preset_height_mm - height_mm) <= tolerance
            if width_matches and height_matches and preset_sheet_name == preferred_sheet_name:
                return preset

    for preset in LABEL_PRESETS:
        _, _, _, preset_width_mm, preset_height_mm = preset[:5]
        width_matches = abs(preset_width_mm - width_mm) <= tolerance
        height_matches = abs(preset_height_mm - height_mm) <= tolerance
        if width_matches and height_matches:
            return preset
    return None


def find_sheet_preset_for_label_size(width_mm, height_mm, preferred_sheet_name=None, tolerance=0.01):
    if preferred_sheet_name == CUSTOM_SHEET_PRESET:
        return None
    if preferred_sheet_name and preferred_sheet_name in SHEET_STOCK_PRESET_BY_NAME:
        return SHEET_STOCK_PRESET_BY_NAME[preferred_sheet_name]
    return None


def sync_sheet_preset_from_label_preset(preset_lookup):
    selected_preset = st.session_state.get("preset_select")
    dimensions = preset_lookup.get(selected_preset)
    configure_wrap_preset(dimensions[2] if dimensions else None)
    if not dimensions:
        st.session_state["printer_type_select"] = PRINTER_TYPE_LABEL
        st.session_state["page_format_select"] = LABEL_PRINTER_PAGE_FORMAT
        st.session_state.pop("auto_sheet_stock_notice", None)
        return

    width_mm, height_mm, preferred_sheet_name = dimensions
    st.session_state["label_width_mm_slider"] = round(width_mm, 2)
    st.session_state["label_height_mm_slider"] = round(height_mm, 2)
    st.session_state["label_width_in_slider"] = round(width_mm / 25.4, 4)
    st.session_state["label_height_in_slider"] = round(height_mm / 25.4, 4)

    if preferred_sheet_name == CUSTOM_SHEET_PRESET:
        st.session_state["printer_type_select"] = PRINTER_TYPE_SHEET
        st.session_state["sheet_setup_select"] = SHEET_SETUP_CUSTOM
        if st.session_state.get("page_format_select") == LABEL_PRINTER_PAGE_FORMAT:
            st.session_state["page_format_select"] = (
                "A4" if selected_preset.startswith("LabTAG ") else "Letter"
            )
        st.session_state["auto_sheet_stock_notice"] = (
            "This preset is supplied on sheets. Exact pitch and margins are not "
            "stored, so Sheet printer with custom spacing has been selected."
        )
        return

    matching_sheet = find_sheet_preset_for_label_size(
        width_mm,
        height_mm,
        preferred_sheet_name=preferred_sheet_name,
    )
    if matching_sheet:
        st.session_state["printer_type_select"] = PRINTER_TYPE_SHEET
        st.session_state["sheet_setup_select"] = SHEET_SETUP_PRESET
        st.session_state["sheet_preset_select"] = matching_sheet["name"]
        st.session_state["page_format_select"] = matching_sheet["page_format"]
        st.session_state["auto_sheet_stock_notice"] = (
            f"Sheet printer and {matching_sheet['name']} were selected automatically."
        )
    else:
        st.session_state["printer_type_select"] = PRINTER_TYPE_LABEL
        st.session_state["page_format_select"] = LABEL_PRINTER_PAGE_FORMAT
        st.session_state.pop("auto_sheet_stock_notice", None)


def selected_label_preset_record():
    """Resolve saved options even when Custom Size has changed display units."""
    selected = st.session_state.get("preset_select")
    for item in LABEL_PRESETS:
        if any(selected == format_label_preset_option(item[0], item[1], item[2], units)
               for units in (UNIT_MM, UNIT_INCH_FRACTIONAL, UNIT_INCH_DECIMAL)):
            return item
    return None


def remembered_label_preset_record():
    name = st.session_state.get("last_label_preset_name", TEMPLATE_DEFAULTS["last_label_preset_name"])
    return next((item for item in LABEL_PRESETS if item[0] == name),
                next(item for item in LABEL_PRESETS
                     if item[0] == TEMPLATE_DEFAULTS["last_label_preset_name"]))


def sync_label_size_mode():
    units = st.session_state.get("units_select", UNIT_MM)
    if st.session_state.get("label_size_mode_select") == LABEL_SIZE_PRESET:
        item = remembered_label_preset_record()
        option = format_label_preset_option(item[0], item[1], item[2], units)
        st.session_state["preset_select"] = option
        sync_sheet_preset_from_label_preset({
            option: (item[3], item[4], item[5] if len(item) > 5 else None)
        })
    else:
        item = selected_label_preset_record()
        if item:
            st.session_state["last_label_preset_name"] = item[0]
            apply_label_size_to_state(item[3], item[4])
        st.session_state["preset_select"] = "Custom"
        st.session_state["printer_type_select"] = PRINTER_TYPE_LABEL
        st.session_state["page_format_select"] = LABEL_PRINTER_PAGE_FORMAT
        st.session_state.pop("auto_sheet_stock_notice", None)


def apply_sheet_preset_to_state(preset):
    matching_label_preset = find_label_preset_for_label_size(
        preset["label_width_mm"],
        preset["label_height_mm"],
        preferred_sheet_name=preset["name"],
    )
    preset_option = None
    if matching_label_preset:
        name, display_width, display_height, _, _ = matching_label_preset[:5]
        units = st.session_state.get("units_select", UNIT_MM)
        preset_option = format_label_preset_option(
            name,
            display_width,
            display_height,
            units,
        )

    apply_label_size_to_state(
        preset["label_width_mm"],
        preset["label_height_mm"],
        preset_option=preset_option,
    )
    st.session_state["page_format_select"] = preset["page_format"]
    st.session_state["page_margin_top_mm_input"] = preset["margin_top_mm"]
    st.session_state["page_margin_right_mm_input"] = preset["margin_right_mm"]
    st.session_state["page_margin_bottom_mm_input"] = preset["margin_bottom_mm"]
    st.session_state["page_margin_left_mm_input"] = preset["margin_left_mm"]
    st.session_state["label_gap_horizontal_mm_input"] = preset["gap_horizontal_mm"]
    st.session_state["label_gap_vertical_mm_input"] = preset["gap_vertical_mm"]


def sheet_capacity(
    page_width_mm,
    page_height_mm,
    label_width_mm,
    label_height_mm,
    margin_left_mm,
    margin_right_mm,
    margin_top_mm,
    margin_bottom_mm,
    gap_horizontal_mm,
    gap_vertical_mm,
):
    usable_width = max(0, page_width_mm - margin_left_mm - margin_right_mm)
    usable_height = max(0, page_height_mm - margin_top_mm - margin_bottom_mm)

    if label_width_mm <= 0 or label_height_mm <= 0:
        return 0, 0

    columns = int((usable_width + gap_horizontal_mm + 1e-6) // (label_width_mm + gap_horizontal_mm))
    rows = int((usable_height + gap_vertical_mm + 1e-6) // (label_height_mm + gap_vertical_mm))
    return max(0, columns), max(0, rows)


def overflow_message(fields, subject):
    rows_overlap = "text rows overlap" in fields
    names = sorted(field for field in fields if field != "text rows overlap")
    parts = []
    if names:
        parts.append(f"{subject} text that does not fit and is cut off at the edge: "
                     + ", ".join(names) + ".")
    if rows_overlap:
        parts.append("Text rows overlap because the font is taller than the row spacing.")
    return " ".join(parts) + (" Reduce the font size or padding, shorten or hide fields, "
                              "or increase the label size or row height factor.")


def page_size_mm(page_format):
    if page_format == "A4":
        return A4[0] / mm, A4[1] / mm
    if page_format == "A4 Landscape":
        return A4[1] / mm, A4[0] / mm
    if page_format == "Letter":
        return letter[0] / mm, letter[1] / mm
    if page_format == "Letter Landscape":
        return letter[1] / mm, letter[0] / mm
    return None, None


# Keep each slider + exact-value pair on one row in the sidebar: Streamlit
# columns enforce a minimum width and wrap to a second row in the
# default-width sidebar, so pin the input column to a compact fixed width
# (wide enough to keep the number input's +/- step buttons) and let the
# slider shrink to fill the remaining space.
_SIZE_ROW_CSS = """
<style>
section[data-testid="stSidebar"] [class*="st-key-sizerow_"] [data-testid="stHorizontalBlock"] {
    flex-wrap: nowrap !important;
    gap: 0.5rem !important;
}
section[data-testid="stSidebar"] [class*="st-key-sizerow_"] [data-testid="stColumn"] {
    min-width: 0 !important;
    width: auto !important;
    flex: 1 1 auto !important;
}
section[data-testid="stSidebar"] [class*="st-key-sizerow_"] [data-testid="stColumn"]:last-child {
    min-width: 8rem !important;
    width: 8rem !important;
    flex: 0 0 8rem !important;
}
</style>
"""


def _size_row_columns(key):
    with st.container(key=f"sizerow_{key}"):
        return st.columns([3, 2], gap="small")


def _sync_widget_value(canonical_key, widget_key):
    st.session_state[canonical_key] = st.session_state[widget_key]


def _sync_inches_input(canonical_key, widget_key, min_value, max_value):
    parsed = parse_inches_text(st.session_state[widget_key])
    if parsed is not None and parsed > 0:
        st.session_state[canonical_key] = round(max(min_value, min(max_value, parsed)), 4)


def slider_with_input(label, slider_min, slider_max, key, step=1,
                      input_min=None, input_max=None, help=None, format=None):
    """A slider plus an exact-value box sharing one session-state value.

    The box accepts values beyond the slider range (bounded only by
    input_min/input_max); the slider then pins to its nearest end.
    """
    slider_key = f"{key}__slider"
    input_key = f"{key}__input"
    value = st.session_state[key]
    st.session_state[slider_key] = max(slider_min, min(slider_max, value))
    st.session_state[input_key] = value
    slider_col, input_col = _size_row_columns(key)
    with slider_col:
        st.slider(label, slider_min, slider_max, step=step, key=slider_key,
                  help=help, on_change=_sync_widget_value, args=(key, slider_key))
    with input_col:
        st.number_input(f"{label} exact value", min_value=input_min, max_value=input_max,
                        step=step, key=input_key, label_visibility="hidden", format=format,
                        help="Type an exact value — it can go beyond the slider range.",
                        on_change=_sync_widget_value, args=(key, input_key))
    return st.session_state[key]


def fraction_slider_with_input(label, key, input_min=0.05, input_max=40.0, help=None):
    """Fractional-inch slider (1/16 in steps) plus a box accepting fractions or decimals."""
    options = [i / 16 for i in range(int(INCH_SLIDER_MIN * 16), int(INCH_SLIDER_MAX * 16) + 1)]
    slider_key = f"{key}__slider"
    input_key = f"{key}__input"
    value = float(st.session_state[key])
    st.session_state[slider_key] = min(options, key=lambda opt: abs(opt - value))
    st.session_state[input_key] = format_inches_text(value)
    slider_col, input_col = _size_row_columns(key)
    with slider_col:
        st.select_slider(label, options=options, key=slider_key,
                         format_func=format_fractional_inches, help=help,
                         on_change=_sync_widget_value, args=(key, slider_key))
    with input_col:
        st.text_input(f"{label} exact value", key=input_key, label_visibility="hidden",
                      help='Type a fraction like "2 3/4" or "5/8", or a decimal like "2.75" — '
                           "it can go beyond the slider range.",
                      on_change=_sync_inches_input, args=(key, input_key, input_min, input_max))
    return float(st.session_state[key])


def detect_default_split_column(columns):
    if not columns:
        return None

    for candidate in PREFERRED_SPLIT_COLUMNS:
        if candidate in columns:
            return candidate

    lowered = {column.lower(): column for column in columns}
    for candidate in PREFERRED_SPLIT_COLUMNS:
        if candidate.lower() in lowered:
            return lowered[candidate.lower()]

    return columns[0]


def detect_default_code_column(columns):
    if not columns:
        return None

    for candidate in PREFERRED_CODE_COLUMNS:
        if candidate in columns:
            return candidate

    lowered = {column.lower(): column for column in columns}
    for candidate in PREFERRED_CODE_COLUMNS:
        if candidate.lower() in lowered:
            return lowered[candidate.lower()]

    return columns[0]


def unique_column_name(base_name, existing_columns):
    if base_name not in existing_columns:
        existing_columns.add(base_name)
        return base_name

    suffix = 2
    while f"{base_name}_{suffix}" in existing_columns:
        suffix += 1

    unique_name = f"{base_name}_{suffix}"
    existing_columns.add(unique_name)
    return unique_name


def build_split_dataframe(
    df,
    split_enabled,
    split_column,
    primary_delimiter,
    secondary_split_enabled=False,
    secondary_delimiter="",
):
    if df is None:
        return None, [], []

    result = df.copy()
    if not split_enabled or split_column not in result.columns or not primary_delimiter:
        return result, [], []

    existing_columns = set(result.columns.tolist())
    source_values = result[split_column].apply(
        lambda value: "" if pd.isna(value) else str(value)
    )
    primary_parts_per_row = [
        [part.strip() for part in value.split(primary_delimiter)]
        for value in source_values
    ]

    max_primary_parts = max((len(parts) for parts in primary_parts_per_row), default=0)
    if max_primary_parts <= 1:
        return result, [], []

    primary_columns = []

    for primary_index in range(max_primary_parts):
        column_name = unique_column_name(
            f"{split_column}_split_{primary_index + 1}",
            existing_columns,
        )
        primary_columns.append(column_name)
        result[column_name] = [
            parts[primary_index] if primary_index < len(parts) else ""
            for parts in primary_parts_per_row
        ]

    secondary_columns = []
    if secondary_split_enabled and secondary_delimiter:
        for primary_index, primary_column in enumerate(primary_columns, start=1):
            secondary_parts_per_row = []
            max_secondary_parts = 0

            for value in result[primary_column].tolist():
                if secondary_delimiter in value:
                    secondary_parts = [
                        part.strip() for part in value.split(secondary_delimiter)
                    ]
                else:
                    secondary_parts = [value]
                secondary_parts_per_row.append(secondary_parts)
                if len(secondary_parts) > 1:
                    max_secondary_parts = max(max_secondary_parts, len(secondary_parts))

            if max_secondary_parts <= 1:
                continue

            for secondary_index in range(max_secondary_parts):
                column_name = unique_column_name(
                    f"{split_column}_split_{primary_index}_{secondary_index + 1}",
                    existing_columns,
                )
                secondary_columns.append(column_name)
                result[column_name] = [
                    parts[secondary_index]
                    if len(parts) > 1 and secondary_index < len(parts)
                    else ""
                    for parts in secondary_parts_per_row
                ]

    ordered_columns = []
    for column in df.columns.tolist():
        ordered_columns.append(column)
        if column == split_column:
            ordered_columns.extend(primary_columns)
            ordered_columns.extend(secondary_columns)

    ordered_columns.extend(
        column for column in result.columns.tolist() if column not in ordered_columns
    )

    return result[ordered_columns], primary_columns, secondary_columns


def effective_combine_parts(parts, affixes_enabled):
    """Parts as used to build the ID: text before and after values is kept
    while switched off, but only used when it is on."""
    if affixes_enabled:
        return parts
    return [{**part, "prefix": "", "suffix": ""} for part in parts]


def draft_widget(key, default):
    """Give a window control its draft value just before it is drawn.

    Streamlit shows a stored value only if it was assigned in the same run,
    and a window reruns on its own, so (re)assign it every time; otherwise a
    control appearing later shows blank and sends that blank back, e.g.
    losing the default "_" delimiter."""
    st.session_state[key] = st.session_state.get(key, default)
    return key


def open_data_dialog(name):
    """Open the split, add or combine window with fresh drafts."""
    for key in [key for key in st.session_state.keys() if str(key).startswith(DRAFT_PREFIX)]:
        del st.session_state[key]
    st.session_state[DATA_DIALOG_KEY] = name


def close_data_dialog():
    st.session_state[DATA_DIALOG_KEY] = None


def apply_split():
    state = st.session_state
    state["split_column_select"] = state["draft_split_column"]
    state["split_primary_delimiter_input"] = state["draft_split_delimiter"]
    state["split_secondary_enabled_check"] = state["draft_split_second_enabled"]
    state["split_secondary_delimiter_input"] = state.get(
        "draft_split_second_delimiter", state["split_secondary_delimiter_input"])
    state["split_column_enabled_check"] = True
    close_data_dialog()


def remove_split():
    st.session_state["split_column_enabled_check"] = False
    close_data_dialog()


def draft_fixed_fields():
    state = st.session_state
    return clean_fixed_fields([
        {"column": state.get(f"draft_add_name_{row}", ""), "value": state.get(f"draft_add_value_{row}", "")}
        for row in state.get("draft_add_rows", [])
    ])


def add_draft_field_row():
    state = st.session_state
    state["draft_add_rows"] = [*state["draft_add_rows"], state["draft_add_next"]]
    state["draft_add_next"] += 1


def remove_draft_field_row(row):
    st.session_state["draft_add_rows"] = [
        other for other in st.session_state["draft_add_rows"] if other != row
    ]


def apply_fixed_fields():
    st.session_state["fixed_fields"] = draft_fixed_fields()
    close_data_dialog()


def draft_combine_parts():
    state = st.session_state
    saved = {part["column"]: part for part in clean_parts(state.get("combine_fields"))}
    return [
        {
            "column": column,
            "prefix": state.get(f"draft_prefix_{column}", saved.get(column, {}).get("prefix", "")),
            "suffix": state.get(f"draft_suffix_{column}", saved.get(column, {}).get("suffix", "")),
        }
        for column in state.get("draft_combine_columns", [])
    ]


def apply_combine():
    """Add the combined ID column; the first time, make it the code column."""
    state = st.session_state
    state["combine_fields"] = draft_combine_parts()
    state["combine_column_name_input"] = state["draft_combine_name"]
    state["combine_delimiter_input"] = state["draft_combine_delimiter"]
    state["combine_affixes_enabled_check"] = state["draft_combine_affixes"]
    if not state.get("combine_enabled_check"):
        state["_combine_claim_code"] = True
    state["combine_enabled_check"] = True
    close_data_dialog()


def remove_combine():
    st.session_state["combine_enabled_check"] = False
    close_data_dialog()


def follow_combined_column_in_code_setting(new_column):
    """Keep the code column on the combined ID while it is renamed, or
    switched off and on again, instead of falling back to the default."""
    last_column = st.session_state.get("_combine_last_column")
    code_column = st.session_state.get("code_column_select")
    if new_column and st.session_state.pop("_combine_claim_code", False):
        st.session_state["code_column_select"] = new_column
    elif last_column and code_column == last_column and new_column != last_column:
        if new_column:
            st.session_state["code_column_select"] = new_column
        else:
            st.session_state["_combine_claim_code"] = True
    st.session_state["_combine_last_column"] = new_column


def filter_mask_for_rule(df, column, operator, query):
    if df.empty:
        return pd.Series(False, index=df.index)

    if column == "All Columns":
        values = df.astype(str)
        blank_values = df.isna() | df.astype(str).apply(lambda col: col.str.strip().eq(""))
    else:
        values = df[[column]].astype(str)
        blank_values = df[[column]].isna() | df[[column]].astype(str).apply(lambda col: col.str.strip().eq(""))

    if operator == "Is blank":
        return blank_values.any(axis=1)
    if operator == "Is not blank":
        return ~blank_values.any(axis=1)

    query = "" if query is None else str(query)
    if not query:
        return pd.Series(True, index=df.index)

    if operator == "Equals":
        return values.apply(lambda col: col.str.casefold().eq(query.casefold())).any(axis=1)
    if operator == "Does not contain":
        return ~values.apply(lambda col: col.str.contains(query, case=False, na=False, regex=False)).any(axis=1)
    return values.apply(lambda col: col.str.contains(query, case=False, na=False, regex=False)).any(axis=1)


def apply_filter_rules(df, rules, match_mode):
    active_rules = [
        rule for rule in rules
        if rule["operator"] in ("Is blank", "Is not blank") or rule["query"]
    ]
    if not active_rules:
        return df.copy()

    masks = [
        filter_mask_for_rule(df, rule["column"], rule["operator"], rule["query"])
        for rule in active_rules
    ]
    if match_mode == FILTER_MATCH_ANY:
        combined_mask = masks[0].copy()
        for mask in masks[1:]:
            combined_mask = combined_mask | mask
    else:
        combined_mask = masks[0].copy()
        for mask in masks[1:]:
            combined_mask = combined_mask & mask
    return df[combined_mask].copy()


# ======================================================
# Draw a single label directly onto a ReportLab canvas
# ======================================================

def draw_label_on_canvas(
    c,
    df_row,
    x,
    y,
    visible_columns,
    code_column,
    code_type="QR",
    highlight_column=None,
    label_font="Helvetica",
    label_font_size=7,
    label_width=70,
    label_height=35,
    qr_size=18,
    barcode_width=25,
    barcode_height=10,
    row_height_factor=0.9,
    sidebar_factor=0.25,
    highlight_padding=2,
    padding=4,
    show_border=True,
    show_column_names=True,
    side_highlight=False,
    qr_left_offset=2,
    text_left_offset=0,
    column_label_map=None,
    highlight_color=None,
    col_name_width_ratio=0.35,
    code_position="Left",
    barcode_text_position="Beside barcode",
    barcode_above_columns=None,
    wrap_tag=None,
    overflow=None,
    barcode_bar_mm=None,
    code_placeholder=None,
):
    """Draw one label. If `overflow` is a set, the display names of fields
    that do not fit in the text area are added to it. With `barcode_bar_mm`
    barcodes keep that bar width; otherwise they fill `barcode_width`.
    With `code_placeholder` an outline with that text replaces the code."""
    wrap_active = wrap_tag and wrap_tag["enabled"]
    if wrap_active:
        error = wrap_layout_error(wrap_tag, label_width, label_height)
        if error:
            raise ValueError(error)
        tear_x = x + (label_width - wrap_tag["width"]) * mm
        x += wrap_tag["leader"] * mm
        label_width -= wrap_tag["leader"] + wrap_tag["width"]
        c.saveState()
        clip_region(c, x, y, label_width, label_height)

    def font_variant(base_font, variant):
        variants = {
            "Helvetica": {
                "regular": "Helvetica",
                "bold": "Helvetica-Bold",
                "italic": "Helvetica-Oblique",
                "bold_italic": "Helvetica-BoldOblique",
            },
            "Times-Roman": {
                "regular": "Times-Roman",
                "bold": "Times-Bold",
                "italic": "Times-Italic",
                "bold_italic": "Times-BoldItalic",
            },
            "Courier": {
                "regular": "Courier",
                "bold": "Courier-Bold",
                "italic": "Courier-Oblique",
                "bold_italic": "Courier-BoldOblique",
            },
        }
        return variants.get(base_font, variants["Helvetica"]).get(variant, base_font)

    if highlight_color is None:
        highlight_color = colors.black

    lw_pt = label_width * mm
    lh_pt = label_height * mm
    pad_pt = padding * mm
    column_label_map = column_label_map or {}

    # ---- 1. Outer border ----
    if show_border:
        c.saveState()
        c.setStrokeColor(colors.lightgrey)
        c.setLineWidth(0.5)
        c.rect(x, y, lw_pt, lh_pt, stroke=1, fill=0)
        c.restoreState()

    # Never let content spill onto neighbouring labels on a sheet.
    if not wrap_active:
        c.saveState()
        clip_region(c, x, y, label_width, label_height)

    # ---- 2. Sidebar Logic ----
    side_col_width = 0
    if side_highlight and highlight_column:
        side_col_width = lw_pt * sidebar_factor
        col_name = column_label_map.get(highlight_column, highlight_column)
        value = str(df_row[highlight_column])
        font_size = label_font_size

        val_w = stringWidth(value, font_variant(label_font, "bold"), font_size) + highlight_padding
        nam_w = stringWidth(f"{col_name}:", font_variant(label_font, "italic"), font_size) if col_name else 0
        gap = 1 * mm if col_name else 0
        total_h = nam_w + gap + val_w
        sidebar_bottom = y + (lh_pt - total_h) / 2

        if col_name:
            c.saveState()
            c.setFillColor(colors.black)
            c.setFont(font_variant(label_font, "italic"), font_size)
            c.translate(x + side_col_width / 2, sidebar_bottom + nam_w / 2)
            c.rotate(90)
            c.drawCentredString(0, 0, f"{col_name}:")
            c.restoreState()

        val_rect_y = sidebar_bottom + nam_w + gap
        is_white_strip = highlight_color == colors.white
        c.saveState()
        c.setFillColor(highlight_color)
        if is_white_strip:
            c.setStrokeColor(colors.black)
            c.setLineWidth(0.5)
            c.rect(x, val_rect_y, side_col_width, val_w, fill=1, stroke=1)
            c.setFillColor(colors.black)
        else:
            c.rect(x, val_rect_y, side_col_width, val_w, fill=1, stroke=0)
            c.setFillColor(colors.white)
        c.setFont(font_variant(label_font, "bold"), font_size)
        c.translate(x + side_col_width / 2, val_rect_y + val_w / 2)
        c.rotate(90)
        c.drawCentredString(0, 0, value)
        c.restoreState()

    stacked_barcode = (
        code_column is not None and code_type == "Barcode"
        and barcode_text_position != "Beside barcode"
    )
    above_columns = []
    below_columns = []
    if stacked_barcode:
        selected_above = set(barcode_above_columns or [])
        above_columns = [col for col in visible_columns if
                         barcode_text_position == "Above barcode" or
                         (barcode_text_position == "Above and below barcode" and col in selected_above)]
        below_columns = [col for col in visible_columns if col not in above_columns]
        # Reserve a complete line box for each field, including highlight padding.
        stacked_row_height = max(label_font_size + 4, label_font_size * 1.5 * row_height_factor)
        code_gap = 2 * mm
        block_height = (barcode_height * mm + len(visible_columns) * stacked_row_height
                        + bool(above_columns) * code_gap + bool(below_columns) * code_gap)
        stacked_bottom = y + (lh_pt - block_height) / 2
        stacked_code_y = stacked_bottom + len(below_columns) * stacked_row_height + bool(below_columns) * code_gap

    # ---- 3. Code (QR/Barcode) Logic ----
    text_x = x + side_col_width + pad_pt
    text_right = x + lw_pt - pad_pt  # default: text fills to right edge

    if code_column is not None and code_type != "None":
        val = str(df_row[code_column])

        if code_type == "QR":
            qr_pt = qr_size * mm
            code_y = y + (lh_pt - qr_pt) / 2
            qrobj = qr.QrCodeWidget(val, barLevel=QR_ERROR_CORRECTION)
            b = qrobj.getBounds()
            scale = qr_pt / max(b[2] - b[0], b[3] - b[1])
            d = Drawing(qr_pt, qr_pt, transform=[scale, 0, 0, scale, 0, 0])
            d.add(qrobj)

            if code_position == "Right":
                code_x = x + lw_pt - qr_pt - (qr_left_offset * mm)
                text_right = code_x - 2 * mm
            else:
                code_x = x + side_col_width + (qr_left_offset * mm)
                text_x = code_x + qr_pt + 2 * mm
            if code_placeholder:
                draw_code_placeholder(c, code_x, code_y, qr_pt, qr_pt, code_placeholder)
            else:
                renderPDF.draw(d, c, code_x, code_y)

        elif code_type == "Barcode":
            bw_pt = barcode_width * mm
            bh_pt = barcode_height * mm
            if code_placeholder:
                bw_pt = min(bw_pt, lw_pt - side_col_width - 2 * qr_left_offset * mm)
            code_y = y + (lh_pt - bh_pt) / 2

            if stacked_barcode:
                code_y = stacked_code_y
                code_x = (x + lw_pt - bw_pt - qr_left_offset * mm
                          if code_position == "Right" else
                          x + side_col_width + qr_left_offset * mm)
            elif code_position == "Right":
                code_x = x + lw_pt - bw_pt - (qr_left_offset * mm)
                text_right = code_x - 2 * mm
            else:
                code_x = x + side_col_width + (qr_left_offset * mm)
                text_x = code_x + bw_pt + 2 * mm
            if code_placeholder:
                draw_code_placeholder(c, code_x, code_y, bw_pt, bh_pt, code_placeholder)
            else:
                # Shorter values keep the same bar width, so align them to the outer edge.
                draw_code128(c, val, code_x, code_y, bw_pt, bh_pt, barcode_bar_mm, align=code_position)

    text_x += text_left_offset * mm
    avail_w = text_right - text_x

    # ---- 4. Text Rows Logic ----
    row_count = max(len(visible_columns), 1)
    row_height = ((lh_pt - 2 * pad_pt) / row_count) * row_height_factor
    text_y_start = y + lh_pt - pad_pt - row_height * 0.1

    name_right_x = text_x + avail_w * col_name_width_ratio
    val_left_x = text_x + avail_w * (col_name_width_ratio + 0.05)

    text_rows = [(col, text_y_start - idx * row_height) for idx, col in enumerate(visible_columns)]
    if stacked_barcode:
        text_rows = []
        for columns, top in (
            (above_columns, stacked_code_y + barcode_height * mm + code_gap + len(above_columns) * stacked_row_height),
            (below_columns, stacked_code_y - code_gap),
        ):
            text_rows.extend((col, top - idx * stacked_row_height - label_font_size - 2)
                             for idx, col in enumerate(columns))

    if overflow is not None and not stacked_barcode and len(visible_columns) > 1 \
            and row_height < label_font_size:
        overflow.add("text rows overlap")

    for col_name, y_pos in text_rows:
        val = str(df_row[col_name])
        display_name = column_label_map.get(col_name, col_name)
        if overflow is not None:
            value_font = font_variant(label_font, "bold" if col_name == highlight_column else "regular")
            value_left = val_left_x if show_column_names else text_x
            name_left = name_right_x - stringWidth(
                f"{display_name}:", font_variant(label_font, "italic"), label_font_size)
            if (value_left + stringWidth(val, value_font, label_font_size) > text_right + 0.01
                    # Names may use the 2 mm gutter beside the code.
                    or (show_column_names and display_name and name_left < text_x - 2 * mm)
                    or y_pos - 0.25 * label_font_size < y
                    or y_pos + 0.75 * label_font_size > y + lh_pt):
                overflow.add(display_name or col_name)

        c.saveState()
        # A blank display name (renamed to nothing) prints the value alone.
        if show_column_names and display_name:
            c.setFont(font_variant(label_font, "italic"), label_font_size)
            c.setFillColor(colors.black)
            c.drawRightString(name_right_x, y_pos, f"{display_name}:")

        draw_x = val_left_x if show_column_names else text_x

        if col_name == highlight_column:
            c.setFont(font_variant(label_font, "bold"), label_font_size)
            v_w = stringWidth(val, font_variant(label_font, "bold"), label_font_size) + highlight_padding
            highlight_height = max(6, label_font_size + 2)
            highlight_y = y_pos - (label_font_size * 0.3)
            is_white = highlight_color == colors.white
            c.setFillColor(highlight_color)
            if is_white:
                c.setStrokeColor(colors.black)
                c.setLineWidth(0.5)
                c.rect(draw_x - 2, highlight_y, v_w, highlight_height, fill=1, stroke=1)
                c.setFillColor(colors.black)
            else:
                c.rect(draw_x - 2, highlight_y, v_w, highlight_height, fill=1, stroke=0)
                c.setFillColor(colors.white)
            c.drawString(draw_x, y_pos, val)
        else:
            c.setFont(font_variant(label_font, "regular"), label_font_size)
            c.setFillColor(colors.black)
            c.drawString(draw_x, y_pos, val)
        c.restoreState()

    c.restoreState()
    if wrap_active:
        draw_tear_off(c, df_row, tear_x, y, label_height, wrap_tag,
                      font=label_font, labels=column_label_map, border=show_border)


# ======================================================
# Multi-label PDF sheet
# ======================================================
def generate_sheet_direct(
    df,
    visible_columns,
    code_column,
    code_type,
    highlight_column,
    label_font,
    label_font_size,
    label_width,
    label_height,
    qr_size,
    barcode_width,
    barcode_height,
    row_height_factor,
    sidebar_factor,
    highlight_padding,
    padding=4,
    show_border=True,
    show_column_names=True,
    side_highlight=False,
    qr_left_offset=2,
    text_left_offset=0,
    column_label_map=None,
    highlight_color=None,
    col_name_width_ratio=0.35,
    code_position="Left",
    page_format="LabelPrinter",
    page_margin=5,
    label_gap=2,
    page_margin_top=None,
    page_margin_right=None,
    page_margin_bottom=None,
    page_margin_left=None,
    label_gap_horizontal=None,
    label_gap_vertical=None,
    repeat_count=1,
    sheet_start_slot=1,
    barcode_text_position="Beside barcode",
    barcode_above_columns=None,
    wrap_tag=None,
    overflow=None,
    barcode_bar_mm=None,
    code_placeholder=None,
):
    if page_margin_top is None:
        page_margin_top = page_margin
    if page_margin_right is None:
        page_margin_right = page_margin
    if page_margin_bottom is None:
        page_margin_bottom = page_margin
    if page_margin_left is None:
        page_margin_left = page_margin
    if label_gap_horizontal is None:
        label_gap_horizontal = label_gap
    if label_gap_vertical is None:
        label_gap_vertical = label_gap

    if page_format == "A4":
        page_width, page_height = A4
    elif page_format == "A4 Landscape":
        page_height, page_width = A4
    elif page_format == "Letter":
        page_width, page_height = letter
    elif page_format == "Letter Landscape":
        page_height, page_width = letter
    elif page_format == "LabelPrinter":
        page_width = label_width * mm
        page_height = label_height * mm
        page_margin_top = page_margin_right = page_margin_bottom = page_margin_left = 0
        label_gap_horizontal = label_gap_vertical = 0
    else:
        page_width, page_height = A4

    margin_top = page_margin_top * mm
    margin_right = page_margin_right * mm
    margin_bottom = page_margin_bottom * mm
    margin_left = page_margin_left * mm
    gap_horizontal = label_gap_horizontal * mm
    gap_vertical = label_gap_vertical * mm

    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=(page_width, page_height))

    x = margin_left
    y = page_height - label_height * mm - margin_top
    if page_format in SHEET_PAGE_FORMAT_OPTIONS:
        capacity_columns, capacity_rows = sheet_capacity(
            page_width / mm,
            page_height / mm,
            label_width,
            label_height,
            page_margin_left,
            page_margin_right,
            page_margin_top,
            page_margin_bottom,
            label_gap_horizontal,
            label_gap_vertical,
        )
        labels_per_sheet = capacity_columns * capacity_rows
        if labels_per_sheet:
            start_slot_index = max(0, min(int(sheet_start_slot or 1), labels_per_sheet) - 1)
            start_column = start_slot_index % capacity_columns
            start_row = start_slot_index // capacity_columns
            x = margin_left + start_column * (label_width * mm + gap_horizontal)
            y = page_height - label_height * mm - margin_top - start_row * (label_height * mm + gap_vertical)

    for _, row in df.iterrows():
        for _ in range(repeat_count):
            draw_label_on_canvas(
                c, row, x, y,
                visible_columns,
                code_column,
                code_type,
                highlight_column,
                label_font,
                label_font_size,
                label_width,
                label_height,
                qr_size,
                barcode_width,
                barcode_height,
                row_height_factor,
                sidebar_factor,
                highlight_padding,
                padding=padding,
                show_border=show_border,
                show_column_names=show_column_names,
                side_highlight=side_highlight,
                qr_left_offset=qr_left_offset,
                text_left_offset=text_left_offset,
                column_label_map=column_label_map,
                highlight_color=highlight_color,
                col_name_width_ratio=col_name_width_ratio,
                code_position=code_position,
                barcode_text_position=barcode_text_position,
                barcode_above_columns=barcode_above_columns,
                wrap_tag=wrap_tag,
                overflow=overflow,
                barcode_bar_mm=barcode_bar_mm,
                code_placeholder=code_placeholder,
            )

            x += label_width * mm + gap_horizontal
            if x + label_width * mm > page_width - margin_right + 0.01:
                x = margin_left
                y -= label_height * mm + gap_vertical
                if y < margin_bottom - 0.01:
                    c.showPage()
                    x = margin_left
                    y = page_height - label_height * mm - margin_top

    c.save()
    buffer.seek(0)
    return buffer


def pdf_page_png(pdf_bytes, scale):
    image = pdfium.PdfDocument(pdf_bytes)[0].render(scale=scale).to_pil()
    png = io.BytesIO()
    image.save(png, format="PNG")
    return png.getvalue()


def widest_rows(df, columns, font, font_size):
    """The rows holding each column's widest value: if these fit, every row fits."""
    indexes = []
    for column in columns:
        widths = df[column].astype(str).map(lambda value: stringWidth(value, font, font_size))
        if len(widths):
            indexes.append(widths.idxmax())
    return df.loc[list(dict.fromkeys(indexes))]


def find_overflow(df, design):
    """Fields that do not fit on some label, checked without building the PDF."""
    found = set()
    scratch = canvas.Canvas(io.BytesIO(), pagesize=(design["label_width"] * mm, design["label_height"] * mm))
    for _, row in widest_rows(df, design["visible_columns"], design["label_font"],
                              design["label_font_size"]).iterrows():
        draw_label_on_canvas(scratch, row, 0, 0, overflow=found, **design)
    return found


def alignment_test_pdf(design, sheet, labels_per_sheet):
    """One sheet of numbered, outlined label positions for checking printer alignment."""
    positions = pd.DataFrame({"Position": [str(i) for i in range(1, labels_per_sheet + 1)]})
    font_size = max(5, min(24, design["label_height"] * 0.35 / 0.3528 - 2 * design["padding"]))
    test_design = {**design, "visible_columns": ["Position"], "code_column": None, "code_type": "None",
                   "highlight_column": None, "side_highlight": False, "show_border": True,
                   "show_column_names": False, "label_font_size": font_size, "wrap_tag": None,
                   "column_label_map": {}}
    return generate_sheet_direct(positions, **test_design, **sheet, sheet_start_slot=1).getvalue()


# ======================================================
# Streamlit UI
# ======================================================
st.set_page_config(layout="wide")
st.title(APP_NAME)
clear_layout_settings_state_if_requested()

# ======================
# Start page
# ======================
if st.session_state.df is None:
    st.write(
        "PlantID Label Designer generates customizable plant sample labels from a spreadsheet. "
        "Each row becomes a label: choose which columns appear as text, and optionally encode any "
        "field as a QR code or barcode. Labels can be sized for label printers or sheet stock, "
        "then exported as a PDF."
    )

    st.subheader("1. Choose your data")
    data_choice = st.radio(
        "Data source", [START_DATA_UPLOAD, START_DATA_EXAMPLE],
        horizontal=True, key="start_data_choice", label_visibility="collapsed",
    )
    start_df, data_error, data_source = None, None, None
    if data_choice == START_DATA_UPLOAD:
        data_file = st.file_uploader(
            "Upload a CSV or Excel (.xlsx) file", type=["csv", "xlsx"], key="start_data_file",
            help="One row per plant or sample, with any column names — for example PlantID, "
                 "Genotype, Treatment, Rep. Excel files use the first sheet.",
        )
        if data_file is not None:
            start_df, data_error = read_label_table(data_file.getvalue(), data_file.name)
            data_source = data_file.name
    else:
        with open(os.path.join(os.path.dirname(__file__), EXAMPLE_CSV_FILENAME), "rb") as example_csv:
            start_df, data_error = read_label_csv(example_csv.read())
        data_source = "Example dataset"

    if data_error:
        st.error(data_error)
    elif start_df is not None:
        columns_text = ", ".join(start_df.columns[:8]) + (", …" if len(start_df.columns) > 8 else "")
        st.success(f"{len(start_df)} rows · columns: {columns_text}")
    with open(os.path.join(os.path.dirname(__file__), EXAMPLE_CSV_FILENAME), "rb") as example_csv:
        st.download_button(
            "Download example CSV", data=example_csv.read(), file_name=EXAMPLE_CSV_FILENAME,
            mime="text/csv", key="download_example_csv_btn", on_click="ignore",
            help="A sample phenotyping dataset to use as a template for your own experiment.",
        )

    st.subheader("2. Choose a label design")
    st.caption(
        "Every setting can be changed in the designer. Save your design there as a layout file "
        "to reuse it with other datasets."
    )
    layout_choice = st.radio(
        "Label design", [START_LAYOUT_DEFAULT, *EXAMPLE_LAYOUTS, START_LAYOUT_UPLOAD],
        horizontal=True, key="start_layout_choice", label_visibility="collapsed",
    )
    layout_payload, layout_name, layout_error = None, None, None
    if layout_choice == START_LAYOUT_UPLOAD:
        layout_file = st.file_uploader("Upload a layout JSON file", type=["json"], key="start_layout_file")
        if layout_file is not None:
            layout_name = layout_file.name
            try:
                layout_payload = json.loads(layout_file.getvalue().decode("utf-8"))
                layout_error = read_layout_file(layout_payload)[2]
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                layout_error = f"Could not read the layout file: {exc}"
            if layout_error:
                st.error(layout_error)

    ready = start_df is not None and (
        layout_choice != START_LAYOUT_UPLOAD or (layout_payload is not None and not layout_error)
    )
    if st.button("Open Label Designer →", key="start_go_btn", type="primary", disabled=not ready):
        if layout_choice == START_LAYOUT_UPLOAD:
            _, layout_error = apply_template_payload(layout_payload, filename=layout_name)
        elif layout_choice in EXAMPLE_LAYOUTS:
            _, layout_error = load_example_template(EXAMPLE_LAYOUTS[layout_choice])
        else:
            clear_layout_settings_state()
        if layout_error:
            st.error(layout_error)
        else:
            st.session_state.df = start_df
            st.session_state.pop("print_unticked_rows", None)
            st.session_state.pop("row_search_input", None)
            st.session_state.data_source = data_source
            st.session_state.scroll_to_top = True
            st.rerun()

    render_version_footer()
    st.stop()

if st.session_state.get("scroll_to_top"):
    st.session_state.scroll_to_top = False
    st.iframe("""
        <script>
            (function() {
                function scrollToTop() {
                    var main = window.parent.document.querySelector('section[data-testid="stMain"]');
                    if (main) main.scrollTop = 0;
                    window.parent.scrollTo(0, 0);
                }
                scrollToTop();
                setTimeout(scrollToTop, 100);
            })();
        </script>
    """, height=1)

# ==========================================
# Section order containers
# ==========================================
summary_container = st.container()
preview_container = st.container()
filter_container = st.container()
export_container = st.container()

split_column_options = st.session_state.df.columns.tolist()
default_split_column = detect_default_split_column(split_column_options)
ensure_bool("split_column_enabled_check", TEMPLATE_DEFAULTS["split_column_enabled_check"])
ensure_choice("split_column_select", split_column_options, default_split_column)
ensure_text_value("split_primary_delimiter_input", TEMPLATE_DEFAULTS["split_primary_delimiter_input"])
ensure_bool("split_secondary_enabled_check", TEMPLATE_DEFAULTS["split_secondary_enabled_check"])
ensure_text_value("split_secondary_delimiter_input", TEMPLATE_DEFAULTS["split_secondary_delimiter_input"])
ensure_bool("rename_columns_check", TEMPLATE_DEFAULTS["rename_columns_check"])
ensure_dict_value("column_label_overrides", TEMPLATE_DEFAULTS["column_label_overrides"])

active_df, generated_split_columns, generated_secondary_split_columns = build_split_dataframe(
    st.session_state.df,
    st.session_state.get("split_column_enabled_check", False),
    st.session_state.get("split_column_select"),
    st.session_state.get("split_primary_delimiter_input", "_"),
    st.session_state.get("split_secondary_enabled_check", False),
    st.session_state.get("split_secondary_delimiter_input", "-"),
)

# Fields with the same value on every row, then one ID combined from fields
# (after splitting and adding, so split parts and new fields can be used)
st.session_state["fixed_fields"] = clean_fixed_fields(st.session_state.get("fixed_fields"))
split_df = active_df
active_df, added_fixed_columns, fixed_field_problems = add_fixed_fields(
    active_df, st.session_state["fixed_fields"]
)
combine_column_options = active_df.columns.tolist()
ensure_bool("combine_enabled_check", TEMPLATE_DEFAULTS["combine_enabled_check"])
ensure_text_value("combine_column_name_input", TEMPLATE_DEFAULTS["combine_column_name_input"])
ensure_text_value("combine_delimiter_input", TEMPLATE_DEFAULTS["combine_delimiter_input"])
ensure_bool("combine_affixes_enabled_check", TEMPLATE_DEFAULTS["combine_affixes_enabled_check"])
st.session_state["combine_fields"] = [
    part for part in clean_parts(st.session_state.get("combine_fields"))
    if part["column"] in combine_column_options
]
combine_base_df = active_df
active_df, combined_column, combine_error = build_combined_dataframe(
    active_df,
    st.session_state["combine_enabled_check"],
    st.session_state["combine_column_name_input"],
    effective_combine_parts(st.session_state["combine_fields"],
                            st.session_state["combine_affixes_enabled_check"]),
    st.session_state["combine_delimiter_input"],
)
if combined_column and st.session_state["combine_affixes_enabled_check"]:
    # Text before or after a value goes into the field itself too, so the
    # label, filters and CSV show p1 wherever the ID does.
    active_df = add_affixes_to_fields(active_df, st.session_state["combine_fields"])
follow_combined_column_in_code_setting(combined_column)

# Resolve code column before sidebar sections so visible column defaults can use it
_all_active_columns = active_df.columns.tolist()
default_code_column = detect_default_code_column(_all_active_columns)
if "code_column_select" not in st.session_state or st.session_state.get("code_column_select") not in _all_active_columns:
    st.session_state["code_column_select"] = default_code_column

with filter_container:
    st.subheader("2. Filter & Select Rows")
    st.caption(
        "Use row ranges, filters, and the Print checkboxes to control which records are included in the exported PDF."
    )

    table_col, controls_col = st.columns([4, 1])
    with controls_col:
        total_rows = len(active_df)
        ensure_bool("row_range_enabled_check", TEMPLATE_DEFAULTS["row_range_enabled_check"])
        row_range_enabled = st.checkbox(
            "Limit by row range",
            key="row_range_enabled_check",
            help="Use 1-based row numbers from the current dataset, for example 20 to 100.",
        )
        if row_range_enabled:
            if (
                st.session_state.get("row_range_start_input", 1) == 1
                and st.session_state.get("row_range_end_input", 1) == 1
                and total_rows > 1
            ):
                st.session_state["row_range_end_input"] = total_rows
            ensure_int_range("row_range_start_input", 1, 1, max(1, total_rows))
            ensure_int_range("row_range_end_input", max(1, total_rows), 1, max(1, total_rows))
            if st.session_state["row_range_end_input"] < st.session_state["row_range_start_input"]:
                st.session_state["row_range_end_input"] = st.session_state["row_range_start_input"]

            row_start_col, row_end_col = st.columns(2)
            with row_start_col:
                row_range_start = st.number_input(
                    "Start row",
                    min_value=1,
                    max_value=max(1, total_rows),
                    step=1,
                    key="row_range_start_input",
                )
            with row_end_col:
                row_range_end = st.number_input(
                    "End row",
                    min_value=1,
                    max_value=max(1, total_rows),
                    step=1,
                    key="row_range_end_input",
                )
            if row_range_end < row_range_start:
                st.warning("End row must be greater than or equal to start row.")
        else:
            row_range_start = 1
            row_range_end = total_rows

        filter_rules = []
        filter_match_mode = TEMPLATE_DEFAULTS["filter_match_mode_select"]
        ensure_bool("filter_enabled_check", TEMPLATE_DEFAULTS["filter_enabled_check"])
        filter_enabled = st.checkbox(
            "Add a filter",
            key="filter_enabled_check",
            help="Filter rows by one or more columns before using the manual Print checkboxes.",
        )

        if filter_enabled:
            filter_column_options = ["All Columns"] + active_df.columns.tolist()
            ensure_int_range("filter_count_input", TEMPLATE_DEFAULTS["filter_count_input"], 1, 5)
            filter_count = st.number_input(
                "Number of filters",
                min_value=1,
                max_value=5,
                step=1,
                key="filter_count_input",
            )
            if filter_count > 1:
                ensure_choice("filter_match_mode_select", FILTER_MATCH_OPTIONS, TEMPLATE_DEFAULTS["filter_match_mode_select"])
                filter_match_mode = st.selectbox(
                    "Combine filters",
                    FILTER_MATCH_OPTIONS,
                    key="filter_match_mode_select",
                )

            for filter_index in range(int(filter_count)):
                suffix = filter_index + 1
                column_key = f"filter_{suffix}_column_select"
                operator_key = f"filter_{suffix}_operator_select"
                query_key = f"filter_{suffix}_query_input"

                ensure_choice(column_key, filter_column_options, "All Columns")
                ensure_choice(operator_key, FILTER_OPERATOR_OPTIONS, "Contains")
                st.caption(f"Filter {suffix}")
                filter_column = st.selectbox(
                    f"Filter {suffix} column",
                    filter_column_options,
                    key=column_key,
                )
                filter_operator = st.selectbox(
                    f"Filter {suffix} operator",
                    FILTER_OPERATOR_OPTIONS,
                    key=operator_key,
                )
                filter_query = ""
                if filter_operator not in ("Is blank", "Is not blank"):
                    filter_query = st.text_input(
                        f"Filter {suffix} text",
                        placeholder="Type to filter...",
                        key=query_key,
                    )
                filter_rules.append(
                    {
                        "column": filter_column,
                        "operator": filter_operator,
                        "query": filter_query,
                    }
                )

    if row_range_enabled and row_range_end < row_range_start:
        filtered_df = active_df.iloc[0:0].copy()
    else:
        row_limited_df = active_df.iloc[row_range_start - 1:row_range_end].copy()
        filtered_df = apply_filter_rules(row_limited_df, filter_rules, filter_match_mode)

    with table_col:
        search = st.text_input(
            "Search rows", key="row_search_input", placeholder="Search any column, e.g. B73",
            help="Show only rows containing this text, to tick or untick them together. Searching changes "
                 "which rows are shown, not which are printed: ticks on rows hidden by the search are kept.",
        ).strip()
        shown_df = apply_filter_rules(
            filtered_df, [{"column": "All Columns", "operator": "Contains", "query": search}], FILTER_MATCH_ALL)
        unticked = st.session_state.setdefault("print_unticked_rows", set())
        df_for_selection, row_control_column, print_control_column = build_selection_table(
            active_df, shown_df, unticked)

        scope = "matching" if search else "all"
        shown_rows = list(shown_df.index)
        select_col, deselect_col, count_col = st.columns([1, 1, 3], vertical_alignment="center")
        select_col.button(f"Select {scope}", key="select_rows_btn", on_click=set_rows_ticked,
                          args=(shown_rows, True), disabled=shown_df.empty, width="stretch")
        deselect_col.button(f"Deselect {scope}", key="deselect_rows_btn", on_click=set_rows_ticked,
                            args=(shown_rows, False), disabled=shown_df.empty, width="stretch")
        ticked_count = sum(idx not in unticked for idx in filtered_df.index)
        count_col.caption(
            (f"{len(shown_df)} of {len(filtered_df)} rows match “{search}”. " if search else
             f"{len(filtered_df)} of {len(active_df)} rows pass the row range and filters. ")
            + f"**{ticked_count}** ticked for printing.")

        # A new key whenever the shown rows or ticks change outside the editor, so
        # the editor never re-applies earlier edits to different rows.
        editor_key = f"editor_{st.session_state.get('print_editor_version', 0)}_{hash(tuple(shown_rows))}"
        st.data_editor(
            df_for_selection,
            column_config={
                print_control_column: st.column_config.CheckboxColumn(print_control_column, default=True),
                row_control_column: st.column_config.NumberColumn(row_control_column, help="Row number in the uploaded dataset."),
            },
            disabled=[row_control_column] + active_df.columns.tolist(),
            width="stretch",
            hide_index=True,
            key=editor_key,
            on_change=record_print_edits,
            args=(editor_key, shown_rows, print_control_column),
        )

    df_to_use = ticked_rows(filtered_df, st.session_state["print_unticked_rows"])
    print_row_numbers = [active_df.index.get_loc(index) + 1 for index in df_to_use.index]

    if df_to_use.empty:
        st.warning("No rows selected for printing. Please filter or check boxes above.")

    # Keep the data as shown here, including split, added and combined
    # columns, e.g. to reuse a combined ID elsewhere.
    new_columns = [column for column in active_df.columns if column not in st.session_state.df.columns]
    with st.container(horizontal=True, vertical_alignment="center"):
        st.markdown("**Download CSV**", width="content")
        st.download_button(
            f"All rows ({len(active_df)})", data=table_to_csv(active_df),
            file_name=export_filename(st.session_state.data_source, "all_rows"), mime="text/csv",
            icon=":material/download:", key="download_all_rows_csv_btn", on_click="ignore",
            help="Every row of the data, including any split, added and combined columns.",
        )
        st.download_button(
            f"Ticked rows ({len(df_to_use)})", data=table_to_csv(df_to_use),
            file_name=export_filename(st.session_state.data_source, "ticked_rows"), mime="text/csv",
            icon=":material/download:", key="download_ticked_rows_csv_btn", on_click="ignore",
            disabled=df_to_use.empty,
            help="Only the rows that pass the row range and filters and are ticked for printing.",
        )
    if new_columns:
        st.caption(f"Includes the new columns {', '.join(new_columns)}.")

# ---- Sidebar ----
st.html(_SIZE_ROW_CSS)

normalize_export_state()
active_sheet_preset_name = st.session_state.get("sheet_preset_select")
active_sheet_preset = SHEET_STOCK_PRESET_BY_NAME.get(active_sheet_preset_name)
if (
    st.session_state.get("printer_type_select") != PRINTER_TYPE_SHEET
    or st.session_state.get("sheet_setup_select") != SHEET_SETUP_PRESET
):
    active_sheet_preset = None
if active_sheet_preset:
    apply_sheet_preset_to_state(active_sheet_preset)

# Advanced settings are hidden by default; their saved values still apply.
# Re-assigning keeps a hidden widget's value, which Streamlit would otherwise drop.
for key in ADVANCED_KEYS:
    if key in st.session_state:
        st.session_state[key] = st.session_state[key]
# The toggle is drawn below the sections; its state from the last interaction
# decides which controls they show.
show_advanced = st.session_state.get("show_advanced_toggle", False)

# 1. Data Fields
with st.sidebar.expander("Data Fields", expanded=True):
    st.caption(
        "Choose which data fields appear on the label and how they are formatted."
    )
    visible_column_options = active_df.columns.tolist()
    _code_col = st.session_state.get("code_column_select", default_code_column)
    visible_column_defaults = [col for col in visible_column_options if col != _code_col] or visible_column_options
    ensure_multiselect_choices(
        "visible_columns_multiselect",
        visible_column_options,
        visible_column_defaults,
    )
    visible_columns_widget_key = seed_layout_widget(
        "visible_columns_multiselect",
        st.session_state["visible_columns_multiselect"],
    )
    visible_columns = st.multiselect(
        "Columns to display",
        visible_column_options,
        key=visible_columns_widget_key,
        on_change=sync_layout_widget_value,
        args=("visible_columns_multiselect", visible_columns_widget_key),
        help="Select which CSV columns to print on each label. The order here controls the order text appears on the label.",
    )
    st.session_state["visible_columns_multiselect"] = visible_columns

    split_column_enabled = st.session_state["split_column_enabled_check"]
    split_column = st.session_state["split_column_select"]
    st.markdown("**Edit columns**", help=EDIT_COLUMNS_HELP)
    st.button(
        "Split column",
        icon=":material/call_split:", width="stretch", key="split_fields_btn",
        on_click=open_data_dialog, args=("split",),
        help="Split a column into new fields, e.g. PlantID 2026-Exp1_p301_B73-WW into 2026-Exp1, "
             "p301 and B73-WW. The original column is kept.",
    )
    if split_column_enabled:
        if generated_split_columns:
            st.caption(f"**{split_column}** split into: "
                       + ", ".join(generated_split_columns + generated_secondary_split_columns))
        else:
            st.warning(f"{split_column} is not split: no value contains the delimiter.")

    st.button(
        "Add fields",
        icon=":material/add_box:", width="stretch", key="add_fields_btn",
        on_click=open_data_dialog, args=("add",),
        help="Add fields with the same value on every row, such as Comment = Root_sample "
             "or Date_sampled = 2026-01-01.",
    )
    if added_fixed_columns:
        st.caption("Added: " + ", ".join(
            f"**{row['column']}** = `{row['value']}`" for row in st.session_state["fixed_fields"]
            if row["column"] in added_fixed_columns))
    for problem in fixed_field_problems:
        st.warning(problem)

    st.button(
        "Combine to ID",
        icon=":material/join:", width="stretch", key="combine_fields_btn",
        on_click=open_data_dialog, args=("combine",),
        help="Combine fields into one ID, e.g. Geno, Treatment, PlantNumber and Rep into "
             "MN106_HN_p1_r1, to use as the QR code or barcode.",
    )
    if st.session_state["combine_enabled_check"]:
        if combine_error:
            st.warning(combine_error)
        elif combined_column and not active_df.empty:
            st.caption(f"**{combined_column}** for the first row: `{active_df.iloc[0][combined_column]}`")
            blank_rows = rows_with_blank_parts(active_df, st.session_state["combine_fields"])
            if blank_rows:
                st.warning(f"{blank_rows} {'row has' if blank_rows == 1 else 'rows have'} a blank value in a "
                           "combined field, so their IDs are incomplete.")
            if st.session_state.get("code_column_select") != combined_column:
                st.caption(f"Choose **{combined_column}** as the code column to encode it in the "
                           "QR code or barcode.")

    row_index = st.number_input(
        "Preview row",
        min_value=1,
        max_value=max(1, len(filtered_df)),
        value=1,
        help="Choose which record from your dataset to show in the live label preview.",
    ) - 1

    if split_column_enabled and generated_split_columns and not filtered_df.empty:
        preview_columns = generated_split_columns + generated_secondary_split_columns
        preview_values = [str(filtered_df.iloc[row_index][split_column])]
        preview_values.extend(
            str(filtered_df.iloc[row_index][column])
            for column in preview_columns
            if str(filtered_df.iloc[row_index][column])
        )
        st.caption(
            "Split preview: " + " | ".join(f'"{value}"' for value in preview_values)
        )

    repeat_count = st.number_input(
        "Copies per label",
        min_value=1,
        max_value=100,
        value=1,
        help="How many times each record will be printed.",
    )

DIALOG_PREVIEW_ROWS = 5


def preview_caption(df):
    st.caption(f"Preview of the first {min(len(df), DIALOG_PREVIEW_ROWS)} rows")


def close_if_applied(name):
    """Apply and Remove close the window in their callback; rerun the whole
    app so it uses the new settings."""
    if st.session_state.get(DATA_DIALOG_KEY) != name:
        st.rerun()


def apply_buttons(on_apply, disabled, apply_help, on_remove=None, remove_label=None):
    apply_col, remove_col = st.columns(2)
    apply_col.button("Apply", type="primary", width="stretch", key="dialog_apply_btn",
                     disabled=disabled, on_click=on_apply, help=apply_help)
    if on_remove:
        remove_col.button(remove_label, width="stretch", key="dialog_remove_btn", on_click=on_remove)
    st.caption("Nothing changes until you click Apply. Close the window to discard changes.")


@st.dialog("Split a column into new fields", width="large", on_dismiss=close_data_dialog)
def split_column_dialog(df):
    close_if_applied("split")
    state = st.session_state
    st.caption("Create extra columns from an ID-like field, for example PlantID "
               "2026-Exp1_p301_B73-WW into 2026-Exp1, p301 and B73-WW. The original column is kept.")
    options = df.columns.tolist()
    saved_column = state["split_column_select"]
    column_col, delimiter_col = st.columns([2, 1])
    split_column = column_col.selectbox(
        "Column to split",
        options,
        key=draft_widget("draft_split_column", saved_column if saved_column in options else options[0]),
        help="Defaults to the first matching PlantID, Plant_ID, UID, or ID column when available.",
    )
    primary_delimiter = delimiter_col.text_input(
        "First delimiter",
        key=draft_widget("draft_split_delimiter", state["split_primary_delimiter_input"]),
        help="Any character or string can be used, for example _, -, /, or |.",
    )
    second_col, second_delimiter_col = st.columns([2, 1], vertical_alignment="bottom")
    secondary_enabled = second_col.toggle(
        "Apply a second delimiter",
        key=draft_widget("draft_split_second_enabled", state["split_secondary_enabled_check"]),
        help="For example, split B73-WW again on - into B73 and WW.",
    )
    if secondary_enabled:
        second_delimiter_col.text_input(
            "Second delimiter",
            key=draft_widget("draft_split_second_delimiter", state["split_secondary_delimiter_input"]),
            help="Applied to any first-pass split values that still contain the second delimiter.",
        )

    can_apply = False
    if not primary_delimiter:
        st.info("Enter a first delimiter to generate split columns.")
    else:
        preview_df, primary, secondary = build_split_dataframe(
            df,
            True,
            split_column,
            primary_delimiter,
            secondary_enabled,
            state.get("draft_split_second_delimiter", state["split_secondary_delimiter_input"]),
        )
        if primary:
            can_apply = True
            preview_caption(preview_df)
            st.dataframe(preview_df[[split_column, *primary, *secondary]].head(DIALOG_PREVIEW_ROWS),
                         hide_index=True, width="stretch")
        else:
            st.info(f"No value in {split_column} contains the delimiter, so no columns are created.")

    apply_buttons(apply_split, not can_apply, "Create the new columns and close.",
                  remove_split if state["split_column_enabled_check"] else None, "Stop splitting")


@st.dialog("Add fields with the same value", width="large", on_dismiss=close_data_dialog)
def add_fields_dialog(base_df):
    close_if_applied("add")
    state = st.session_state
    st.caption("Each new field has the same text on every row, for example Comment = Root_sample "
               "or Date_sampled = 2026-01-01. New fields can also be used in a combined ID.")
    if "draft_add_rows" not in state:
        saved = clean_fixed_fields(state.get("fixed_fields")) or [{"column": "", "value": ""}]
        state["draft_add_rows"] = list(range(len(saved)))
        state["draft_add_next"] = len(saved)
        state["draft_add_seed"] = dict(enumerate(saved))
    seed = state["draft_add_seed"]
    header = st.columns([2, 3, 0.4])
    header[0].caption("Field name")
    header[1].caption("Value on every row")
    for row in state["draft_add_rows"]:
        name_col, value_col, remove_col = st.columns([2, 3, 0.4], vertical_alignment="center")
        name_col.text_input(
            "Field name", label_visibility="collapsed", placeholder="e.g. Comment",
            key=draft_widget(f"draft_add_name_{row}", seed.get(row, {}).get("column", "")),
        )
        value_col.text_input(
            "Value on every row", label_visibility="collapsed", placeholder="e.g. Root_sample",
            key=draft_widget(f"draft_add_value_{row}", seed.get(row, {}).get("value", "")),
        )
        remove_col.button("", icon=":material/delete:", key=f"add_field_remove_btn_{row}",
                          help="Remove this field", on_click=remove_draft_field_row, args=(row,))
    st.button("Add another field", icon=":material/add:", key="add_field_row_btn",
              on_click=add_draft_field_row)

    _, added, problems = add_fixed_fields(base_df, draft_fixed_fields())
    for problem in problems:
        st.warning(problem)
    apply_buttons(apply_fixed_fields, False,
                  "Add these fields and close. Fields removed here are taken away.")


@st.dialog("Combine fields into an ID", width="large", on_dismiss=close_data_dialog)
def combine_fields_dialog(base_df):
    close_if_applied("combine")
    state = st.session_state
    st.caption("Build one ID from several fields, for example Geno, Treatment, PlantNumber and Rep "
               "into MN106_HN_p1_r1, to encode in the QR code or barcode.")
    options = base_df.columns.tolist()
    saved_parts = clean_parts(state.get("combine_fields"))
    fields_col, delimiter_col, name_col = st.columns([3, 1, 2])
    columns = fields_col.multiselect(
        "Fields, in order",
        options,
        key=draft_widget("draft_combine_columns",
                         [part["column"] for part in saved_parts if part["column"] in options]),
        help="Fields are joined in the order you choose them. To change the order, remove a "
             "field and add it again.",
    )
    delimiter_col.text_input(
        "Delimiter",
        key=draft_widget("draft_combine_delimiter", state["combine_delimiter_input"]),
        help="Written between fields, for example _, -, or a dot. Leave it empty to join "
             "fields with nothing between them.",
    )
    name_col.text_input(
        "New column name",
        key=draft_widget("draft_combine_name", state["combine_column_name_input"]),
        help="The combined ID appears as a new column with this name, first in the data.",
    )
    affixes_enabled = st.toggle(
        "Add text before or after fields",
        key=draft_widget("draft_combine_affixes", state["combine_affixes_enabled_check"]),
        help="For example p before PlantNumber turns 1 into p1, and r before Rep turns 1 into r1. "
             "The text is added to those fields too, so the label and CSV show p1 and r1.",
    )
    saved = {part["column"]: part for part in saved_parts}
    if affixes_enabled and columns:
        header = st.columns([2, 1, 1])
        header[1].caption("Text before")
        header[2].caption("Text after")
        for column in columns:
            field_col, prefix_col, suffix_col = st.columns([2, 1, 1], vertical_alignment="center")
            field_col.markdown(column)
            prefix_col.text_input(
                f"Text before {column}", label_visibility="collapsed", placeholder="none",
                key=draft_widget(f"draft_prefix_{column}", saved.get(column, {}).get("prefix", "")),
            )
            suffix_col.text_input(
                f"Text after {column}", label_visibility="collapsed", placeholder="none",
                key=draft_widget(f"draft_suffix_{column}", saved.get(column, {}).get("suffix", "")),
            )

    parts = draft_combine_parts()
    preview_df, preview_column, error = build_combined_dataframe(
        base_df.head(DIALOG_PREVIEW_ROWS), True,
        state["draft_combine_name"],
        effective_combine_parts(parts, affixes_enabled),
        state["draft_combine_delimiter"],
    )
    if error:
        st.info(error)
    else:
        preview_caption(base_df)
        if affixes_enabled:
            preview_df = add_affixes_to_fields(preview_df, parts)
        st.dataframe(preview_df[[preview_column, *columns]], hide_index=True, width="stretch")
        blank_rows = rows_with_blank_parts(base_df, parts)
        if blank_rows:
            st.warning(f"{blank_rows} {'row has' if blank_rows == 1 else 'rows have'} a blank "
                       "value in a combined field, so their IDs are incomplete.")
    apply_buttons(apply_combine, bool(error),
                  "Add the ID as a column and close. The first time, it also becomes the code column.",
                  remove_combine if state["combine_enabled_check"] else None, "Remove combined ID")


def close_preset_browser():
    st.session_state["preset_browser_open"] = False


# A dialog opens centred with its top in view, so the search box is always
# visible; the old popover could open above the top of short windows.
@st.dialog("Find a label size", width="large", on_dismiss=close_preset_browser)
def preset_browser(preset_size_options, preset_records, preset_dimension_lookup):
    query = st.text_input(
        "Search label presets",
        placeholder="Zebra, 4x2, 101.6 x 50.8 mm…",
        key="label_preset_search",
        help="Search by brand, product number, or width × height. Sizes without units match inches or mm; fractions such as 2 1/4 x 1 1/4 also work.",
    )
    matches = [option for option in preset_size_options
               if label_preset_matches(preset_records[option], query)]
    matches.sort(key=lambda option: (
        option != st.session_state["preset_select"],
        label_preset_table_row(preset_records[option])["Brand"].casefold(),
        label_preset_table_row(preset_records[option])["Type"].casefold(),
        preset_records[option][3],
        preset_records[option][4],
        preset_records[option][0].casefold(),
    ))
    st.caption(f"{len(matches)} of {len(preset_size_options)} presets · Width × height · Select a row to apply")
    if matches:
        # A changed result set gets fresh selection state so a row index
        # from an earlier search can never select a different preset.
        result_id = hashlib.sha256(json.dumps(matches).encode()).hexdigest()[:16]
        table_key = layout_widget_key(f"label_preset_table_{result_id}")
        st.dataframe(
            pd.DataFrame([label_preset_table_row(preset_records[option])
                          for option in matches]),
            hide_index=True,
            width=900,
            # Short enough that the dialog fits a laptop screen; the table scrolls.
            height=min(318, 38 + 35 * len(matches)),
            row_height=35,
            column_config={
                "Size (in)": st.column_config.TextColumn(width=150),
                "Size (mm)": st.column_config.TextColumn(width=130),
                "Brand": st.column_config.TextColumn(width=110),
                "Type": st.column_config.TextColumn(width=130),
                "Product / template": st.column_config.TextColumn(width=330),
            },
            key=table_key,
            selection_mode="single-row",
            on_select=lambda key=table_key, options=matches, lookup=preset_dimension_lookup: (
                sync_preset_table_selection(key, options, lookup)
            ),
        )
    else:
        st.info("No matching presets. Try another size or brand, or choose Custom Size in the sidebar.")
    st.caption(f"Selected: {preset_records[st.session_state['preset_select']][0]}")
    if not st.session_state.get("preset_browser_open"):
        st.rerun()  # A preset was chosen: close and apply it to the whole app.


# 2. Label Size
with st.sidebar.expander("Label Size", expanded=False):
    st.caption(
        "Choose a preset label size or set an exact custom width and height."
    )
    if active_sheet_preset:
        st.caption(
            f"Using {active_sheet_preset['name']} from Export Labels / PDF, so the exact label size is set from that sheet stock."
        )
    auto_sheet_notice = st.session_state.get("auto_sheet_stock_notice")
    if auto_sheet_notice:
        st.info(auto_sheet_notice)

    if (
        "label_size_mode_select" not in st.session_state
        and st.session_state.get("preset_select") != "Custom"
    ):
        st.session_state["label_size_mode_select"] = LABEL_SIZE_PRESET
    ensure_choice(
        "label_size_mode_select",
        LABEL_SIZE_MODE_OPTIONS,
        TEMPLATE_DEFAULTS["label_size_mode_select"],
    )
    label_size_mode_widget_key = sync_layout_widget("label_size_mode_select")
    label_size_mode = st.radio(
        "Size source",
        LABEL_SIZE_MODE_OPTIONS,
        horizontal=True,
        key=label_size_mode_widget_key,
        help="Use Custom Size for exact dimensions, or Preset size for common label formats.",
        on_change=sync_label_size_mode_widget,
        args=(label_size_mode_widget_key,),
    )
    st.session_state["label_size_mode_select"] = label_size_mode

    units = st.session_state.get("units_select", TEMPLATE_DEFAULTS["units_select"])
    preset_options = ["Custom"] + [
        format_label_preset_option(preset_item[0], preset_item[1], preset_item[2], units)
        for preset_item in LABEL_PRESETS
    ]
    preset_size_options = preset_options[1:]
    preset_dimension_lookup = {
        format_label_preset_option(item[0], item[1], item[2], units): (
            item[3],
            item[4],
            item[5] if len(item) > 5 else None,
        )
        for item in LABEL_PRESETS
    }

    if label_size_mode == LABEL_SIZE_CUSTOM:
        previous_preset = st.session_state.get("preset_select")
        if previous_preset in preset_dimension_lookup:
            seed_width_mm, seed_height_mm = preset_dimension_lookup[previous_preset][:2]
            st.session_state["label_width_mm_slider"] = round(seed_width_mm, 2)
            st.session_state["label_height_mm_slider"] = round(seed_height_mm, 2)
            st.session_state["label_width_in_slider"] = round(seed_width_mm / 25.4, 4)
            st.session_state["label_height_in_slider"] = round(seed_height_mm / 25.4, 4)
        st.session_state["preset_select"] = "Custom"
        unit_options = [UNIT_MM, UNIT_INCH_FRACTIONAL, UNIT_INCH_DECIMAL]
        ensure_choice("units_select", unit_options, TEMPLATE_DEFAULTS["units_select"])
        units = st.selectbox("Units", unit_options, key="units_select")

        if units == UNIT_MM:
            ensure_float_range("label_width_mm_slider", TEMPLATE_DEFAULTS["label_width_mm_slider"], 1.0, 1000.0)
            ensure_float_range("label_height_mm_slider", TEMPLATE_DEFAULTS["label_height_mm_slider"], 1.0, 1000.0)
            label_width = slider_with_input("Width (mm)", 10.0, 200.0, "label_width_mm_slider",
                                            step=0.01, input_min=1.0, input_max=1000.0, format="%.2f")
            label_height = slider_with_input("Height (mm)", 10.0, 200.0, "label_height_mm_slider",
                                             step=0.01, input_min=1.0, input_max=1000.0, format="%.2f")
        elif units == UNIT_INCH_FRACTIONAL:
            ensure_float_range("label_width_in_slider", TEMPLATE_DEFAULTS["label_width_in_slider"], 0.05, 40.0)
            ensure_float_range("label_height_in_slider", TEMPLATE_DEFAULTS["label_height_in_slider"], 0.05, 40.0)
            label_width_in = fraction_slider_with_input("Width (in)", "label_width_in_slider")
            label_height_in = fraction_slider_with_input("Height (in)", "label_height_in_slider")
            label_width, label_height = label_width_in * 25.4, label_height_in * 25.4
        else:
            ensure_float_range("label_width_in_slider", TEMPLATE_DEFAULTS["label_width_in_slider"], 0.05, 40.0)
            ensure_float_range("label_height_in_slider", TEMPLATE_DEFAULTS["label_height_in_slider"], 0.05, 40.0)
            label_width_in = slider_with_input("Width (in)", 0.4, 7.9, "label_width_in_slider",
                                               step=0.01, input_min=0.05, input_max=40.0, format="%.3f")
            label_height_in = slider_with_input("Height (in)", 0.4, 7.9, "label_height_in_slider",
                                                step=0.01, input_min=0.05, input_max=40.0, format="%.3f")
            label_width, label_height = label_width_in * 25.4, label_height_in * 25.4
    else:
        fallback_preset = selected_label_preset_record() or remembered_label_preset_record()
        fallback_option = format_label_preset_option(
            fallback_preset[0], fallback_preset[1], fallback_preset[2], units
        )
        ensure_choice("preset_select", preset_size_options, fallback_option)
        preset_records = dict(zip(preset_size_options, LABEL_PRESETS))
        if st.button("Browse presets", icon=":material/table_view:", width="stretch",
                     key="browse_presets_btn"):
            st.session_state["preset_browser_open"] = True
        selected = preset_records[st.session_state["preset_select"]]
        st.session_state["last_label_preset_name"] = selected[0]
        label_width, label_height = selected[3:5]
        selected_display = label_preset_table_row(selected)
        st.markdown(f"**Selected: {selected[0]}**")
        st.markdown(
            f"**{selected_display['Size (in)']} in**  \n"
            f"{selected_display['Size (mm)']} mm · Width × height"
        )

# Streamlit shows one dialog at a time.
open_dialog = st.session_state.get(DATA_DIALOG_KEY)
if open_dialog == "split":
    split_column_dialog(st.session_state.df)
elif open_dialog == "add":
    add_fields_dialog(split_df)
elif open_dialog == "combine":
    combine_fields_dialog(combine_base_df)

if label_size_mode == LABEL_SIZE_PRESET and st.session_state.get("preset_browser_open"):
    preset_browser(preset_size_options, preset_records, preset_dimension_lookup)

if active_sheet_preset:
    label_width = active_sheet_preset["label_width_mm"]
    label_height = active_sheet_preset["label_height_mm"]

# 3. Code Settings
barcode_text_position = "Beside barcode"
barcode_above_columns = []
with st.sidebar.expander("Code Settings", expanded=False):
    st.caption(
        "Add a machine-readable QR code or barcode to each label."
    )

    if "add_code_check" not in st.session_state:
        st.session_state["add_code_check"] = st.session_state.get("code_type_select") != "None"
    ensure_bool("add_code_check", TEMPLATE_DEFAULTS["add_code_check"])
    add_code = st.checkbox(
        "Add a QR/Barcode",
        key="add_code_check",
        help="Include a machine-readable value, usually the plant or sample ID.",
    )

    if add_code:
        code_type_options = ["QR", "Barcode"]
        ensure_choice("code_type_select", code_type_options, TEMPLATE_DEFAULTS["code_type_select"])
        code_type = st.selectbox(
            "Code type",
            code_type_options,
            key="code_type_select",
            on_change=default_barcode_text_position,
            help="QR codes can be scanned by any smartphone camera. Barcodes (Code 128) suit handheld scanners and take less vertical space.",
        )

        code_column_options = active_df.columns.tolist()
        ensure_choice("code_column_select", code_column_options, default_code_column)
        code_column = st.selectbox("Code column", code_column_options, key="code_column_select",
            help="Which CSV column value is encoded into the QR code or barcode — typically the sample or plant ID.")

        code_position_options = ["Left", "Right"]
        ensure_choice("code_position_select", code_position_options, TEMPLATE_DEFAULTS["code_position_select"])
        code_position = st.selectbox(
            "Code position",
            code_position_options,
            key="code_position_select"
        )

        if code_type == "QR":
            qr_max = max(9, int(label_height - 2))
            ensure_int_range("qr_size_slider", min(18, qr_max), 1, 500)
            qr_size = slider_with_input("QR size (mm)", 8, qr_max, "qr_size_slider",
                step=1, input_min=1, input_max=500,
                help="Side length of the QR code square. Larger codes are easier to scan from a distance but take more label space.")
            barcode_width = barcode_height = 0
            barcode_bar_mm = None
        else:
            text_position_options = ["Beside barcode", "Above barcode", "Below barcode", "Above and below barcode"]
            ensure_choice("barcode_text_position_select", text_position_options,
                          TEMPLATE_DEFAULTS["barcode_text_position_select"])
            barcode_text_position = st.selectbox(
                "Text placement", text_position_options, key="barcode_text_position_select",
                help="Place displayed fields beside, above, below, or on both sides of the barcode.",
            )
            if barcode_text_position == "Above and below barcode":
                ensure_multiselect_choices("barcode_above_columns_multiselect", visible_columns, [])
                above_widget_key = seed_layout_widget(
                    "barcode_above_columns_multiselect", st.session_state["barcode_above_columns_multiselect"])
                st.session_state[above_widget_key] = [
                    col for col in st.session_state[above_widget_key] if col in visible_columns
                ]
                barcode_above_columns = st.multiselect(
                    "Fields above barcode", visible_columns, key=above_widget_key,
                    on_change=sync_layout_widget_value,
                    args=("barcode_above_columns_multiselect", above_widget_key),
                    help="All other displayed fields go below. Field order follows Columns to display.",
                )
                st.session_state["barcode_above_columns_multiselect"] = barcode_above_columns
                below_fields = [col for col in visible_columns if col not in barcode_above_columns]
                st.caption("Fields below barcode: " + (", ".join(below_fields) or "None"))
            ensure_choice("printer_dpi_select", PRINTER_DPI_OPTIONS, DEFAULT_PRINTER_DPI)
            printer_dpi = st.selectbox(
                "Printer resolution", PRINTER_DPI_OPTIONS, key="printer_dpi_select",
                format_func=lambda dpi: f"{dpi} dpi",
                help="The printer's dots per inch, on its spec sheet. The barcode is sized to print "
                     "cleanly at this resolution. Most thermal label printers are 203 dpi (some 300 dpi); "
                     "office laser printers are usually 600 dpi. Use 203 dpi if unsure.")
            barcode_bar_mm = reliable_bar_mm(printer_dpi)
            barcode_width = barcode_width_mm(df_to_use[code_column], barcode_bar_mm)
            st.caption(f"Barcode width: {barcode_width:.1f} mm, set by the longest code value "
                       "so every barcode scans reliably.")
            max_barcode_height = max(6, int(label_height - 5))
            ensure_int_range("barcode_height_slider", TEMPLATE_DEFAULTS["barcode_height_slider"], 1, 500)
            barcode_height = slider_with_input("Barcode height (mm)", 5, max_barcode_height, "barcode_height_slider",
                step=1, input_min=1, input_max=500,
                help="Vertical height of the barcode bars.")
            qr_size = 0

        max_qr_left_offset = max(1, int(label_width / 2))
        ensure_int_range("qr_left_offset_slider", TEMPLATE_DEFAULTS["qr_left_offset_slider"], 0, max_qr_left_offset)
        qr_left_offset = st.session_state["qr_left_offset_slider"]
        if show_advanced:
            qr_left_offset = st.slider("Code offset from edge (mm)", 0, max_qr_left_offset, key="qr_left_offset_slider",
                help="Nudge the code inward from the label edge — useful if the code is being clipped by the label border or printer margin.")
        # The tear-off and loop area of a wrap tag take width from the main label.
        main_label_width = label_width - (
            st.session_state.get("wrap_leader_mm_input", WRAP_DEFAULTS["wrap_leader_mm_input"])
            + st.session_state.get("wrap_tear_width_mm_input", WRAP_DEFAULTS["wrap_tear_width_mm_input"])
            if st.session_state.get("wrap_enabled_check") else 0)
        code_issues, code_cautions = code_problems(
            df_to_use[code_column], print_row_numbers, code_type,
            width_mm=main_label_width - 2 * qr_left_offset, height_mm=label_height,
            qr_size=qr_size, bar_mm=barcode_bar_mm, column=code_column)
        for issue in code_issues:
            st.error(issue)
        for caution in code_cautions:
            st.warning(caution)
    else:
        code_type = "None"
        code_column = None
        code_position = "Left"
        qr_size = barcode_width = barcode_height = 0
        barcode_bar_mm = None
        code_issues = code_cautions = []
        qr_left_offset = st.session_state.get(
            "qr_left_offset_slider",
            TEMPLATE_DEFAULTS["qr_left_offset_slider"],
        )

# 4. Design & Aesthetics
with st.sidebar.expander("Design & Aesthetics", expanded=False):
    st.caption(
        "Adjust the appearance of each label. Turn on **Show advanced settings** at the bottom "
        "of the sidebar sections for the label border, spacing, and offset adjustments."
    )
    ensure_bool("show_border_check", TEMPLATE_DEFAULTS["show_border_check"])
    show_border = st.session_state["show_border_check"]
    if show_advanced:
        show_border = st.checkbox("Show label border", key="show_border_check",
            help="Draw a thin grey border around each label. Useful as a cutting guide on plain paper; "
                 "turn it off for die-cut labels, where a slightly misaligned printer would print it "
                 "on the visible label.")

    ensure_bool("show_column_names_check", TEMPLATE_DEFAULTS["show_column_names_check"])
    show_column_names_widget_key = seed_layout_widget(
        "show_column_names_check",
        st.session_state["show_column_names_check"],
    )
    show_column_names = st.checkbox("Show column names", key=show_column_names_widget_key,
        on_change=sync_layout_widget_value,
        args=("show_column_names_check", show_column_names_widget_key),
        help="Print the CSV column name alongside each value on the label, e.g. 'Genotype: Col-0'.")
    st.session_state["show_column_names_check"] = show_column_names

    ensure_float_range("row_height_factor_slider", TEMPLATE_DEFAULTS["row_height_factor_slider"], 0.1, 1.5)
    row_height_factor = st.session_state["row_height_factor_slider"]
    if show_advanced:
        row_height_factor_widget_key = seed_layout_widget(
            "row_height_factor_slider",
            st.session_state["row_height_factor_slider"],
        )
        row_height_factor = st.slider("Row height factor", 0.1, 1.5, key=row_height_factor_widget_key,
            on_change=sync_layout_widget_value,
            args=("row_height_factor_slider", row_height_factor_widget_key),
            help="Controls line spacing between text rows. Lower values pack more lines in; higher values give more breathing room.")
        st.session_state["row_height_factor_slider"] = row_height_factor

    ensure_int_range("label_padding_slider", TEMPLATE_DEFAULTS["label_padding_slider"], 0, 15)
    label_padding_widget_key = seed_layout_widget(
        "label_padding_slider",
        st.session_state["label_padding_slider"],
    )
    label_padding = st.slider(
        "Inner padding (mm)", 0, 15, key=label_padding_widget_key,
        on_change=sync_layout_widget_value,
        args=("label_padding_slider", label_padding_widget_key),
        help="Space between the label edge and its content.",
    )
    st.session_state["label_padding_slider"] = label_padding

    ensure_int_range("col_name_width_ratio_slider", TEMPLATE_DEFAULTS["col_name_width_ratio_slider"], 0, 60)
    col_name_width_ratio = st.session_state["col_name_width_ratio_slider"] / 100.0
    if show_advanced and show_column_names:
        col_name_width_ratio = st.slider(
            "Column name width (%)", 0, 60, key="col_name_width_ratio_slider",
            help="Percentage of text area reserved for column name labels.",
        ) / 100.0

    max_text_left_offset = max(1, int(label_width / 2))
    ensure_int_range("text_left_offset_slider", TEMPLATE_DEFAULTS["text_left_offset_slider"], 0, max_text_left_offset)
    text_left_offset = st.session_state["text_left_offset_slider"]
    if show_advanced:
        text_left_offset_widget_key = seed_layout_widget(
            "text_left_offset_slider",
            st.session_state["text_left_offset_slider"],
        )
        text_left_offset = st.slider("Text left offset (mm)", 0, max_text_left_offset, key=text_left_offset_widget_key,
            on_change=sync_layout_widget_value,
            args=("text_left_offset_slider", text_left_offset_widget_key),
            help="Shift the text block inward from the left edge. Useful when the code is on the left and overlaps the text.")
        st.session_state["text_left_offset_slider"] = text_left_offset

    label_font_options = ["Helvetica", "Times-Roman", "Courier"]
    ensure_choice("label_font_select", label_font_options, TEMPLATE_DEFAULTS["label_font_select"])
    label_font = st.selectbox("Label font", label_font_options, key="label_font_select")

    ensure_int_range("label_font_size_slider", TEMPLATE_DEFAULTS["label_font_size_slider"], 1, 200)
    label_font_size = slider_with_input("Label font size (pt)", 4, 48, "label_font_size_slider",
        step=1, input_min=1, input_max=200)

    highlight_options = ["None"] + active_df.columns.tolist()
    ensure_choice("highlight_column_select", highlight_options, TEMPLATE_DEFAULTS["highlight_column_select"])
    highlight_column = st.selectbox("Highlight column", highlight_options, key="highlight_column_select",
        help="Make one field stand out by printing its value bold in a filled (black) or outlined (white) box — useful for treatments, genotypes, or experiment blocks.")
    highlight_column = None if highlight_column == "None" else highlight_column

    if highlight_column:
        ensure_choice("highlight_color_select", HIGHLIGHT_COLOR_OPTIONS, TEMPLATE_DEFAULTS["highlight_color_select"])
        highlight_color_name = st.selectbox(
            "Highlight color",
            HIGHLIGHT_COLOR_OPTIONS,
            key="highlight_color_select",
            help="Color used for the inline and side strip highlight.",
        )
        highlight_color = HIGHLIGHT_COLOR_MAP[highlight_color_name]

        ensure_int_range("highlight_padding_slider", TEMPLATE_DEFAULTS["highlight_padding_slider"], 0, 20)
        ensure_bool("side_highlight_check", TEMPLATE_DEFAULTS["side_highlight_check"])
        highlight_padding = st.session_state["highlight_padding_slider"]
        if show_advanced:
            highlight_padding = st.slider("Highlight padding (pt)", 0, 20, key="highlight_padding_slider",
                help="Extra width, in points, added to the box behind the highlighted value.")
        side_highlight = st.checkbox("Side strip highlight", key="side_highlight_check",
            help="Also print the highlighted field vertically in a strip down the left edge of the label.")
    else:
        highlight_color = colors.black
        highlight_padding = 0
        side_highlight = False

    if side_highlight:
        ensure_float_range("sidebar_factor_slider", TEMPLATE_DEFAULTS["sidebar_factor_slider"], 0.05, 0.5)
        sidebar_factor = st.session_state["sidebar_factor_slider"]
        if show_advanced:
            sidebar_factor = st.slider("Sidebar width factor", 0.05, 0.5, key="sidebar_factor_slider",
                help="Width of the side strip as a fraction of the total label width, e.g. 0.1 = 10%.")
    else:
        sidebar_factor = 0

    rename_columns_enabled = st.checkbox(
        "Rename displayed columns",
        key="rename_columns_check",
        help="Override the labels printed on the preview and exported labels without changing the dataset.",
    )
    if rename_columns_enabled:
        column_label_overrides = dict(st.session_state.get("column_label_overrides", {}))
        for column in visible_columns:
            override_key = f"column_label_override_{column}"
            hide_key = f"column_label_hide_{column}"
            if override_key not in st.session_state:
                st.session_state[override_key] = column_label_overrides.get(column, "")
            if hide_key not in st.session_state:
                st.session_state[hide_key] = column_label_overrides.get(column) == ""
            label_col, hide_col = st.columns([3, 1], vertical_alignment="bottom")
            with hide_col:
                hide_name = st.checkbox("Hide", key=hide_key,
                    help=f"Print no name for {column} — only its value.")
            with label_col:
                raw_override = st.text_input(
                    f"Display label for {column}",
                    key=override_key,
                    placeholder="(no name)" if hide_name else column,
                    disabled=hide_name,
                )
            override_value = raw_override.strip()
            # An empty override means "no name"; a space typed into the box
            # asks for the same thing.
            if hide_name or (raw_override and not override_value):
                column_label_overrides[column] = ""
            elif override_value and override_value != column:
                column_label_overrides[column] = override_value
            else:
                column_label_overrides.pop(column, None)
        st.session_state["column_label_overrides"] = column_label_overrides

# Independent fields on the detachable right-hand end of a wrap tag.
# Preserve hidden controls when the feature or code type is toggled off.
for key in WRAP_DEFAULTS:
    if key in st.session_state:
        st.session_state[key] = st.session_state[key]
# Wrap tags (loop-lock strips with a tear-off end) are specialist stock: show
# the section with advanced settings, or whenever a wrap tag is in use.
if show_advanced or st.session_state.get("wrap_enabled_check"):
    with st.sidebar.expander("Wrap tag / tear-off", expanded=False):
        st.caption("Reserve a blank loop area on the left and print an independent identifier on the detachable right end.")
        ensure_bool("wrap_enabled_check", False)
        wrap_enabled = st.checkbox("Enable right-hand tear-off section", key="wrap_enabled_check")
        if active_sheet_preset_name == GEMPLERS_SHEET_NAME:
            st.caption("Gemplers: 11 × 1 in strips, eight per landscape Letter sheet; 2¼ in (57.15 mm) tear-off. Print at actual size / 100%.")
            st.caption("The 101.6 mm blank loop area follows the supplier's main-text template. Adjust it to position content around your stock's lock cutouts.")
            st.markdown(f"[Stock specifications and printable template]({GEMPLERS_SOURCE})")
        if wrap_enabled:
            for key, label, minimum, maximum in (
                ("wrap_leader_mm_input", "Blank loop / lock area (mm)", 0.0, 1000.0),
                ("wrap_tear_width_mm_input", "Right tear-off width (mm)", 1.0, 1000.0),
                ("wrap_padding_mm_input", "Tear-off padding (mm)", 0.0, 20.0),
            ):
                ensure_float_range(key, WRAP_DEFAULTS[key], minimum, maximum)
                st.number_input(label, min_value=minimum, max_value=maximum, step=0.5, key=key)
            ensure_choice("wrap_code_type_select", ["None", "QR", "Barcode"], "QR")
            tear_code_type = st.selectbox("Tear-off code type", ["None", "QR", "Barcode"], key="wrap_code_type_select")
            if tear_code_type != "None":
                ensure_bool("wrap_use_main_code_check", True)
                use_main_code = st.checkbox("Use main tag code data", key="wrap_use_main_code_check")
                if not use_main_code:
                    ensure_choice("wrap_code_column_select", _all_active_columns, default_code_column)
                    st.selectbox("Tear-off code data", _all_active_columns, key="wrap_code_column_select")
                ensure_choice("wrap_code_position_select", ["Left", "Right"], "Left")
                st.selectbox("Tear-off code position", ["Left", "Right"], key="wrap_code_position_select")
                sizes = [("wrap_qr_size_mm_input", "Tear-off QR size (mm)")] if tear_code_type == "QR" else [
                    ("wrap_barcode_height_mm_input", "Tear-off barcode height (mm)"),
                ]
                for key, label in sizes:
                    ensure_float_range(key, WRAP_DEFAULTS[key], 1.0, 500.0)
                    st.number_input(label, min_value=1.0, max_value=500.0, step=0.5, key=key)
                tear_code_column = (st.session_state.get("code_column_select", default_code_column)
                                    if use_main_code else st.session_state["wrap_code_column_select"])
                if tear_code_type == "Barcode":
                    ensure_choice("printer_dpi_select", PRINTER_DPI_OPTIONS, DEFAULT_PRINTER_DPI)
                    if code_type != "Barcode":  # Otherwise set beside the main barcode's settings.
                        st.selectbox("Printer resolution", PRINTER_DPI_OPTIONS, key="printer_dpi_select",
                                     format_func=lambda dpi: f"{dpi} dpi")
                    if tear_code_column in df_to_use.columns:
                        tear_width = barcode_width_mm(df_to_use[tear_code_column],
                                                      reliable_bar_mm(st.session_state["printer_dpi_select"]))
                        st.caption(f"Tear-off barcode width: {tear_width:.1f} mm, set by the longest code value.")
            ensure_bool("wrap_custom_fields_check", False)
            custom_tear_fields = st.checkbox("Customize tear-off fields", key="wrap_custom_fields_check",
                                             help="By default the tear-off follows the main tag's displayed fields and their order.")
            if custom_tear_fields:
                key = "wrap_text_columns_multiselect"
                if st.session_state.get(key) is None:
                    st.session_state[key] = list(visible_columns)
                st.session_state[key] = [col for col in st.session_state[key] if col in _all_active_columns]
                st.multiselect("Tear-off identifier fields", _all_active_columns, key=key,
                               help="Choose fields independently of the main label. Leave empty for a code-only tab.")
            else:
                st.caption("Displayed fields match the main tag: " + (", ".join(visible_columns) or "No text fields"))
            ensure_bool("wrap_show_names_check", True)
            st.checkbox("Show field names on tear-off", key="wrap_show_names_check")
            ensure_float_range("wrap_font_size_input", 7.0, 4.0, 36.0)
            st.number_input("Tear-off font size (pt)", min_value=4.0, max_value=36.0, step=0.5, key="wrap_font_size_input")
            st.caption("Identifier text wraps and shrinks to fit. The main label is confined to the space between the loop area and the tear-off.")

st.sidebar.toggle(
    "Show advanced settings", key="show_advanced_toggle",
    help="Label border, row spacing, offsets, and wrap tags with a tear-off section — "
         "adjustments that most labels don't need.",
)

tear_main_code_column = st.session_state.get("code_column_select", default_code_column)
if tear_main_code_column not in _all_active_columns:
    tear_main_code_column = default_code_column
tear_code_column = (tear_main_code_column if st.session_state.get("wrap_use_main_code_check", True)
                    else st.session_state.get("wrap_code_column_select"))
wrap_tag = wrap_config(st.session_state, visible_columns, tear_main_code_column,
                       df_to_use[tear_code_column] if tear_code_column in df_to_use.columns else ())
wrap_error = wrap_layout_error(wrap_tag, label_width, label_height)
if wrap_error:
    st.sidebar.error(wrap_error)
tear_issues = tear_cautions = []
if wrap_tag["enabled"] and not wrap_error and wrap_tag["code_type"] != "None" \
        and wrap_tag["code_column"] in df_to_use.columns:
    tear_issues, tear_cautions = code_problems(
        df_to_use[wrap_tag["code_column"]], print_row_numbers, wrap_tag["code_type"],
        width_mm=wrap_tag["width"] - 2 * wrap_tag["padding"], height_mm=label_height - 2 * wrap_tag["padding"],
        qr_size=wrap_tag["qr_size"], bar_mm=wrap_tag["bar_mm"], column=wrap_tag["code_column"],
        name="tear-off QR code" if wrap_tag["code_type"] == "QR" else "tear-off barcode")
    for issue in tear_issues:
        st.sidebar.error(issue)
    for caution in tear_cautions:
        st.sidebar.warning(caution)
    if tear_issues:
        wrap_tag["placeholder"] = "Cannot print: see message above"

with st.sidebar:
    st.divider()
    with st.container(border=True):
        st.caption(
            "Save your current label design settings as a reusable layout file that can be loaded on the start screen."
        )
        template_json = json.dumps(
            build_template_payload(label_width_mm=label_width, label_height_mm=label_height),
            indent=2,
        ).encode("utf-8")
        st.download_button(
            "Save Custom Layout",
            data=template_json,
            file_name="plantid_label_template.json",
            mime="application/json",
        )
    st.divider()
    if st.button("↩ Restart — return to Start page", width="stretch"):
        st.session_state["_clear_layout_settings_on_next_run"] = True
        st.session_state.df = None
        st.session_state.data_source = None
        st.rerun()

if rename_columns_enabled:
    column_label_map = {
        column: st.session_state["column_label_overrides"].get(column, column)
        for column in active_df.columns.tolist()
    }
else:
    column_label_map = {column: column for column in active_df.columns.tolist()}

stack_problem = None
if code_type == "Barcode" and barcode_text_position != "Beside barcode":
    above_count = (len(visible_columns) if barcode_text_position == "Above barcode" else
                   len(barcode_above_columns) if barcode_text_position == "Above and below barcode" else 0)
    below_count = len(visible_columns) - above_count
    required_height = (barcode_height * mm
                       + len(visible_columns) * max(label_font_size + 4, label_font_size * 1.5 * row_height_factor)
                       + (bool(above_count) + bool(below_count)) * 2 * mm)
    available_height = (label_height - 2 * label_padding) * mm
    if required_height > available_height:
        field_count = len(visible_columns)
        stack_problem = (
            f"The barcode and {field_count} field{'s' if field_count != 1 else ''} stacked with it need "
            f"{required_height / mm:.1f} mm of height, but the label has {available_height / mm:.1f} mm inside "
            "its padding, so the barcode would be cut off. Show fewer fields, place text beside the barcode, "
            "reduce the barcode height, font size or row spacing, or use a taller label.")
print_problems = code_issues + tear_issues + ([stack_problem] if stack_problem else [])

design = dict(
    visible_columns=visible_columns, code_column=code_column, code_type=code_type,
    highlight_column=highlight_column, label_font=label_font, label_font_size=label_font_size,
    label_width=label_width, label_height=label_height, qr_size=qr_size,
    barcode_width=barcode_width, barcode_height=barcode_height, barcode_bar_mm=barcode_bar_mm,
    code_placeholder="Cannot print: see message above" if code_issues or stack_problem else None,
    row_height_factor=row_height_factor, sidebar_factor=sidebar_factor,
    highlight_padding=highlight_padding, padding=label_padding, show_border=show_border,
    show_column_names=show_column_names, side_highlight=side_highlight,
    qr_left_offset=qr_left_offset, text_left_offset=text_left_offset,
    column_label_map=column_label_map, highlight_color=highlight_color,
    col_name_width_ratio=col_name_width_ratio, code_position=code_position,
    barcode_text_position=barcode_text_position, barcode_above_columns=barcode_above_columns,
    wrap_tag=wrap_tag,
)

with summary_container:
    st.subheader("1. Dataset Summary & Live Preview")
    st.caption(
        "The preview updates live as you change settings in the sidebar. "
        "Use **Preview row** in the Data Fields panel to check how different records look before exporting."
    )
    c1, c2, c3 = st.columns([1, 1, 6], gap="small")
    c1.metric("Original Rows", len(st.session_state.df))
    c2.metric("Filtered Rows", len(filtered_df))
    c3.metric("Data Source", st.session_state.data_source)

    loaded_layout = st.session_state.get("loaded_template_metadata") or {}
    missing_columns = [(description, column) for description, column in loaded_layout.get("columns", [])
                       if column not in _all_active_columns]
    if missing_columns and not loaded_layout.get("columns_dismissed"):
        warning_col, dismiss_col = st.columns([6, 1], vertical_alignment="center")
        warning_col.warning(
            "The loaded layout refers to columns that are not in this dataset, so defaults are used for them: "
            + "; ".join(f"{column} ({description})" for description, column in missing_columns) + "."
        )
        if dismiss_col.button("Dismiss", key="dismiss_missing_columns_btn"):
            loaded_layout["columns_dismissed"] = True
            st.rerun()

    if not filtered_df.empty and not wrap_error:
        if print_problems:
            st.error("**These labels cannot be printed yet.** The settings must work for every selected row, "
                     "so the code is shown as an outline until this is fixed:\n\n"
                     + "\n".join(f"- {problem}" for problem in print_problems))
        for caution in code_cautions + tear_cautions:
            st.warning(caution)
        buffer = io.BytesIO()
        c_prev = canvas.Canvas(buffer, pagesize=(label_width * mm, label_height * mm))
        preview_overflow = set()

        draw_label_on_canvas(c_prev, filtered_df.iloc[row_index], 0, 0,
                             overflow=preview_overflow, **design)
        c_prev.save()
        preview_row_number = active_df.index.get_loc(filtered_df.index[row_index]) + 1
        st.image(pdf_page_png(buffer.getvalue(), 3), caption=f"Previewing dataset row {preview_row_number}")
        if preview_overflow:
            st.warning(overflow_message(preview_overflow, "This label has"))
    elif filtered_df.empty:
        st.info("No rows match the filter for preview.")

with export_container:
    st.subheader("3. Export Options")
    st.caption(
        "Choose a sheet printer for full-page label stock, or a label printer for one label per page, "
        "then download the PDF."
    )

    ensure_choice("printer_type_select", PRINTER_TYPE_OPTIONS, TEMPLATE_DEFAULTS["printer_type_select"])
    printer_type_widget_key = sync_layout_widget("printer_type_select")
    printer_type = st.radio(
        "Printer type",
        PRINTER_TYPE_OPTIONS,
        horizontal=True,
        key=printer_type_widget_key,
        on_change=sync_layout_widget_value,
        args=("printer_type_select", printer_type_widget_key),
        help="Sheet printer tiles labels on A4/Letter stock. Label printer outputs one label per page at the exact Label Size.",
    )
    st.session_state["printer_type_select"] = printer_type

    labels_per_sheet = 0
    sheet_start_slot = 1
    page_format = LABEL_PRINTER_PAGE_FORMAT
    page_margin_top = page_margin_right = page_margin_bottom = page_margin_left = 0.0
    label_gap_horizontal = label_gap_vertical = 0.0

    if printer_type == PRINTER_TYPE_LABEL:
        st.session_state["page_format_select"] = LABEL_PRINTER_PAGE_FORMAT
        st.caption(
            "Label printer exports one label per page at the exact size set in Label Size."
        )
    else:
        ensure_choice("sheet_setup_select", SHEET_SETUP_OPTIONS, TEMPLATE_DEFAULTS["sheet_setup_select"])
        sheet_setup_widget_key = sync_layout_widget("sheet_setup_select")
        sheet_setup = st.radio(
            "Sheet setup",
            SHEET_SETUP_OPTIONS,
            horizontal=True,
            key=sheet_setup_widget_key,
            on_change=sync_layout_widget_value,
            args=("sheet_setup_select", sheet_setup_widget_key),
            help="Use a sheet stock preset for known label templates, or custom sheet spacing for a manual page setup.",
        )
        st.session_state["sheet_setup_select"] = sheet_setup

        if sheet_setup == SHEET_SETUP_PRESET:
            sheet_preset_options = [preset["name"] for preset in SHEET_STOCK_PRESETS]
            ensure_choice("sheet_preset_select", sheet_preset_options, sheet_preset_options[0])
            sheet_preset_widget_key = sync_layout_widget("sheet_preset_select")
            sheet_preset_col, _sheet_preset_spacer = st.columns([2, 3])
            with sheet_preset_col:
                sheet_preset_name = st.selectbox(
                    "Sheet stock preset",
                    sheet_preset_options,
                    key=sheet_preset_widget_key,
                    on_change=sync_sheet_stock_widget,
                    args=(sheet_preset_widget_key,),
                    help="Choose a known tag/dot sheet to apply its measured label size, margins, and label spacing.",
                )
            st.session_state["sheet_preset_select"] = sheet_preset_name

            selected_sheet_preset = SHEET_STOCK_PRESET_BY_NAME.get(sheet_preset_name)
            if selected_sheet_preset:
                page_format = selected_sheet_preset["page_format"]
                st.session_state["page_format_select"] = page_format
                page_margin_top = selected_sheet_preset["margin_top_mm"]
                page_margin_right = selected_sheet_preset["margin_right_mm"]
                page_margin_bottom = selected_sheet_preset["margin_bottom_mm"]
                page_margin_left = selected_sheet_preset["margin_left_mm"]
                label_gap_horizontal = selected_sheet_preset["gap_horizontal_mm"]
                label_gap_vertical = selected_sheet_preset["gap_vertical_mm"]
                st.caption(
                    f"{selected_sheet_preset['columns']} × {selected_sheet_preset['rows']} labels per {page_format} sheet; "
                    f"{selected_sheet_preset['label_width_mm']:.2f} × {selected_sheet_preset['label_height_mm']:.2f} mm labels; "
                    f"{label_gap_horizontal:.2f} mm horizontal gap, {label_gap_vertical:.2f} mm vertical gap."
                )
        else:
            ensure_choice("page_format_select", SHEET_PAGE_FORMAT_OPTIONS, "Letter")
            page_format = st.selectbox(
                "Page size",
                SHEET_PAGE_FORMAT_OPTIONS,
                key="page_format_select",
                help="Choose the paper size and orientation for the sheet PDF.",
            )

            for key in (
                "page_margin_top_mm_input",
                "page_margin_right_mm_input",
                "page_margin_bottom_mm_input",
                "page_margin_left_mm_input",
                "label_gap_horizontal_mm_input",
                "label_gap_vertical_mm_input",
            ):
                ensure_float_range(key, TEMPLATE_DEFAULTS[key], 0.0, 100.0)

            margin_top_col, margin_right_col, margin_bottom_col, margin_left_col = st.columns(4)
            with margin_top_col:
                page_margin_top = st.number_input(
                    "Top margin (mm)",
                    min_value=0.0,
                    max_value=100.0,
                    step=0.5,
                    format="%.2f",
                    key="page_margin_top_mm_input",
                )
            with margin_right_col:
                page_margin_right = st.number_input(
                    "Right margin (mm)",
                    min_value=0.0,
                    max_value=100.0,
                    step=0.5,
                    format="%.2f",
                    key="page_margin_right_mm_input",
                )
            with margin_bottom_col:
                page_margin_bottom = st.number_input(
                    "Bottom margin (mm)",
                    min_value=0.0,
                    max_value=100.0,
                    step=0.5,
                    format="%.2f",
                    key="page_margin_bottom_mm_input",
                )
            with margin_left_col:
                page_margin_left = st.number_input(
                    "Left margin (mm)",
                    min_value=0.0,
                    max_value=100.0,
                    step=0.5,
                    format="%.2f",
                    key="page_margin_left_mm_input",
                )

            gap_horizontal_col, gap_vertical_col = st.columns(2)
            with gap_horizontal_col:
                label_gap_horizontal = st.number_input(
                    "Horizontal label gap (mm)",
                    min_value=0.0,
                    max_value=100.0,
                    step=0.5,
                    format="%.2f",
                    key="label_gap_horizontal_mm_input",
                    help="Space between label columns.",
                )
            with gap_vertical_col:
                label_gap_vertical = st.number_input(
                    "Vertical label gap (mm)",
                    min_value=0.0,
                    max_value=100.0,
                    step=0.5,
                    format="%.2f",
                    key="label_gap_vertical_mm_input",
                    help="Space between label rows.",
                )

    if page_format in SHEET_PAGE_FORMAT_OPTIONS:
        page_width_mm, page_height_mm = page_size_mm(page_format)
        capacity_columns, capacity_rows = sheet_capacity(
            page_width_mm,
            page_height_mm,
            label_width,
            label_height,
            page_margin_left,
            page_margin_right,
            page_margin_top,
            page_margin_bottom,
            label_gap_horizontal,
            label_gap_vertical,
        )
        labels_per_sheet = capacity_columns * capacity_rows
        if labels_per_sheet:
            st.caption(
                f"Current sheet capacity: {capacity_columns} columns × {capacity_rows} rows "
                f"({labels_per_sheet} labels per sheet)."
            )
            ensure_int_range("sheet_start_slot_input", TEMPLATE_DEFAULTS["sheet_start_slot_input"], 1, labels_per_sheet)
            sheet_start_col, _sheet_start_spacer = st.columns([1, 4])
            with sheet_start_col:
                sheet_start_slot = st.number_input(
                    "Start at label position",
                    min_value=1,
                    max_value=labels_per_sheet,
                    step=1,
                    key="sheet_start_slot_input",
                    help="Use the 1-based label position on the first sheet, counted left-to-right then top-to-bottom.",
                )
            start_row = (sheet_start_slot - 1) // capacity_columns + 1
            start_column = (sheet_start_slot - 1) % capacity_columns + 1
            st.caption(f"First label will print at row {start_row}, column {start_column} on the first sheet.")
        else:
            st.warning("The current label size, margins, and gaps do not leave enough printable space for one label.")

    sheet = dict(
        page_format=page_format, page_margin_top=page_margin_top, page_margin_right=page_margin_right,
        page_margin_bottom=page_margin_bottom, page_margin_left=page_margin_left,
        label_gap_horizontal=label_gap_horizontal, label_gap_vertical=label_gap_vertical,
    )
    is_sheet = page_format in SHEET_PAGE_FORMAT_OPTIONS
    if df_to_use.empty:
        export_error = "No rows are selected for printing."
    elif wrap_error:
        export_error = wrap_error
    elif print_problems:
        count = len(print_problems)
        export_error = (f"Fix the {'problem' if count == 1 else f'{count} problems'} with the "
                        "QR code or barcode shown above the preview.")
    elif is_sheet and labels_per_sheet == 0:
        export_error = "The current sheet settings do not fit any labels on the page."
    else:
        export_error = None

    if export_error:
        st.error(f"Cannot export: {export_error}")
    else:
        export_overflow = find_overflow(df_to_use, design)
        if export_overflow:
            st.warning(overflow_message(export_overflow, "Some labels have"))

        if is_sheet and st.toggle("Preview first sheet", key="sheet_preview_toggle",
                                  help="Show how the first page will print on your sheet stock."):
            first_sheet_slots = labels_per_sheet - sheet_start_slot + 1
            first_sheet_rows = df_to_use.head(-(-first_sheet_slots // repeat_count))
            first_sheet = generate_sheet_direct(first_sheet_rows, **design, **sheet,
                                                repeat_count=repeat_count, sheet_start_slot=sheet_start_slot)
            with st.container(border=True, width=640):
                st.image(pdf_page_png(first_sheet.getvalue(), 1.5), caption="First sheet", width=600)

        def labels_pdf():
            return generate_sheet_direct(df_to_use, **design, **sheet, repeat_count=repeat_count,
                                         sheet_start_slot=sheet_start_slot).getvalue()

        st.download_button(
            "Download labels PDF",
            data=labels_pdf,
            file_name=f"plantid_labels_{page_format}.pdf",
            mime="application/pdf",
            type="primary",
            icon=":material/download:",
            on_click="ignore",
        )
        st.caption(f"{len(df_to_use)} records × {repeat_count} "
                   f"{'copy' if repeat_count == 1 else 'copies'} = {len(df_to_use) * repeat_count} labels.")

    if is_sheet and labels_per_sheet:
        st.download_button(
            "Download alignment test page",
            data=lambda: alignment_test_pdf(design, sheet, labels_per_sheet),
            file_name=f"plantid_alignment_test_{page_format}.pdf",
            mime="application/pdf",
            on_click="ignore",
            help="Numbered label outlines only. Print on plain paper at 100% / actual size and hold it "
                 "against your label sheet to check alignment before printing on stock.",
        )

render_version_footer()
