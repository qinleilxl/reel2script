from pydantic import Field
from app.schemas.script import StrictModel


class ScreenplayLine(StrictModel):
    segment_id: str
    text: str


class ScreenplayScene(StrictModel):
    scene_id: str
    heading: str
    cast: list[str]
    lines: list[ScreenplayLine]


class Screenplay(StrictModel):
    format_version: str = "vertical-drama-1.0"
    current_script_id: str
    revision: int = 1
    episode_no: int = Field(ge=1)
    title: str
    scenes: list[ScreenplayScene]
    ending: str
    notes: list[ScreenplayLine]
    text: str
    visible_chars: int
    all_chars: int
    warnings: list[str]
