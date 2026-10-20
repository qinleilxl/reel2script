"""Read-only partial JSON for streaming previews. Never used to validate/publish a script."""

import json


class PartialJSON:
    def __init__(self, text):
        self.text, self.pos = text, 0

    def space(self):
        while self.pos < len(self.text) and self.text[self.pos].isspace():
            self.pos += 1

    def string(self):
        start = self.pos
        self.pos += 1
        escaped = False
        while self.pos < len(self.text):
            c = self.text[self.pos]
            self.pos += 1
            if c == '"' and not escaped:
                return json.loads(self.text[start : self.pos]), True
            escaped = c == "\\" and not escaped
        raw = self.text[start:]
        # Drop only an unfinished escape sequence; do not fabricate a quote in raw evidence.
        for trim in range(min(len(raw), 12)):
            candidate = raw if trim == 0 else raw[:-trim]
            try:
                value = json.loads(candidate + '"')
                return value.encode("utf-8", errors="ignore").decode(), False
            except (ValueError, UnicodeError):
                continue
        return "", False

    def value(self, depth=0):
        self.space()
        if self.pos >= len(self.text) or depth > 16:
            return None, False
        c = self.text[self.pos]
        if c == '"':
            return self.string()
        if c in "[{":
            array, close = c == "[", "]" if c == "[" else "}"
            result = [] if array else {}
            self.pos += 1
            while self.pos < len(self.text):
                self.space()
                if self.pos >= len(self.text):
                    break
                if self.text[self.pos] == close:
                    self.pos += 1
                    return result, True
                key = None
                if not array:
                    if self.text[self.pos] != '"':
                        break
                    key, complete = self.string()
                    self.space()
                    if not complete or self.pos >= len(self.text) or self.text[self.pos] != ":":
                        break
                    self.pos += 1
                value, complete = self.value(depth + 1)
                if value is not None or complete:
                    if array:
                        result.append(value)
                    else:
                        result[key] = value
                if not complete:
                    break
                self.space()
                if self.pos >= len(self.text):
                    break
                if self.text[self.pos] == close:
                    self.pos += 1
                    return result, True
                if self.text[self.pos] != ",":
                    break
                self.pos += 1
            return result, False
        try:
            value, length = json.JSONDecoder().raw_decode(self.text[self.pos :])
            self.pos += length
            return value, True
        except ValueError:
            return None, False


def partial_draft(text):
    try:
        value, _ = PartialJSON(text).value()
        if not isinstance(value, dict):
            return {"characters": [], "scenes": [], "segments": []}
        return {
            key: [item for item in value.get(key, []) if isinstance(item, dict)]
            if isinstance(value.get(key), list)
            else []
            for key in ("characters", "scenes", "segments")
        }
    except (ValueError, RecursionError):
        return {"characters": [], "scenes": [], "segments": []}
