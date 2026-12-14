"""Preserve CSV structure while marking formula-like text as spreadsheet text."""
import csv
import io
import re
import unicodedata

NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")


def spreadsheet_cell(value, *, numeric_text=False):
    if not isinstance(value, str) or not value:
        return value
    if numeric_text and NUMBER.fullmatch(value):
        return value
    for char in value:
        if char in "\t\r\n=+-@＝＋－＠":
            return "'" + value
        if not (char.isspace() or unicodedata.category(char) in {"Cc", "Cf"}):
            break
    return value


class SafeReportCsv:
    def __init__(self, stream):
        self.stream = io.TextIOWrapper(stream, encoding="utf-8-sig", newline="")

    def __iter__(self):
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, quoting=csv.QUOTE_ALL)
        for index, row in enumerate(csv.reader(self.stream)):
            writer.writerow([spreadsheet_cell(cell, numeric_text=index > 0) for cell in row])
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate()

    def close(self):
        self.stream.close()
