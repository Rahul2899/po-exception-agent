"""Hidden supplier quirks. Used by the generator only; the pipeline must never import this."""

from typing import Literal

from pydantic import BaseModel


class Quirks(BaseModel):
    date_locale: Literal["dmy", "mdy"]
    kw_weekday: Literal["monday", "friday"]  # the day this supplier means by "KW 14"
    price_per_100: bool  # quotes prices per 100 pieces
    layout: Literal["table", "list", "two_column", "letter"]


QUIRKS: dict[str, Quirks] = {
    "S01": Quirks(date_locale="dmy", kw_weekday="friday", price_per_100=False, layout="table"),
    "S02": Quirks(date_locale="dmy", kw_weekday="monday", price_per_100=True, layout="list"),
    "S03": Quirks(date_locale="dmy", kw_weekday="friday", price_per_100=False, layout="two_column"),
    "S04": Quirks(date_locale="dmy", kw_weekday="friday", price_per_100=False, layout="letter"),
    "S05": Quirks(date_locale="dmy", kw_weekday="monday", price_per_100=True, layout="table"),
    "S06": Quirks(date_locale="dmy", kw_weekday="friday", price_per_100=False, layout="list"),
    "S07": Quirks(date_locale="dmy", kw_weekday="friday", price_per_100=False, layout="two_column"),
    "S08": Quirks(date_locale="dmy", kw_weekday="monday", price_per_100=False, layout="letter"),
    "S09": Quirks(date_locale="dmy", kw_weekday="friday", price_per_100=False, layout="table"),
    "S10": Quirks(date_locale="dmy", kw_weekday="friday", price_per_100=False, layout="list"),
    "S11": Quirks(date_locale="mdy", kw_weekday="friday", price_per_100=True, layout="two_column"),
    "S12": Quirks(date_locale="mdy", kw_weekday="monday", price_per_100=False, layout="letter"),
}

Layout = Literal["table", "list", "two_column", "letter"]
# supplier -> (share of the stream after which its PDFs switch, new layout); tests monitoring
LAYOUT_CHANGE: dict[str, tuple[float, Layout]] = {"S03": (0.5, "table")}
