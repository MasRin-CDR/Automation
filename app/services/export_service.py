from __future__ import annotations

import csv
import json
import logging
import zipfile
from dataclasses import asdict
from pathlib import Path
from xml.sax.saxutils import escape

from app.database.db_manager import DatabaseManager
from app.utils.time_utils import filename_timestamp


class ExportService:
    def __init__(self, database: DatabaseManager, exports_dir: Path, logger: logging.Logger) -> None:
        self.database = database
        self.exports_dir = exports_dir
        self.logger = logger
        self.exports_dir.mkdir(parents=True, exist_ok=True)

    def export_csv(self) -> Path:
        records = self.database.fetch_all(newest_first=False)
        path = self.exports_dir / f"scraped_data_{filename_timestamp()}.csv"
        with path.open("w", newline="", encoding="utf-8-sig") as file:
            writer = csv.writer(file)
            writer.writerow(["id", "source", "text_content", "text_hash", "created_at"])
            for record in records:
                writer.writerow(
                    [record.id, record.source, record.text_content, record.text_hash, record.created_at]
                )
        self.logger.info("Exported CSV to %s", path)
        return path

    def export_txt(self) -> Path:
        records = self.database.fetch_all(newest_first=False)
        path = self.exports_dir / f"scraped_data_{filename_timestamp()}.txt"
        with path.open("w", encoding="utf-8") as file:
            for record in records:
                file.write(f"ID: {record.id}\n")
                file.write(f"Source: {record.source}\n")
                file.write(f"Created At: {record.created_at}\n")
                file.write(record.text_content)
                file.write("\n\n" + "=" * 80 + "\n\n")
        self.logger.info("Exported TXT to %s", path)
        return path

    def export_json(self) -> Path:
        records = self.database.fetch_all(newest_first=False)
        path = self.exports_dir / f"scraped_data_{filename_timestamp()}.json"
        with path.open("w", encoding="utf-8") as file:
            json.dump([asdict(record) for record in records], file, ensure_ascii=False, indent=2)
        self.logger.info("Exported JSON to %s", path)
        return path

    def export_docx(self) -> Path:
        records = self.database.fetch_all(newest_first=False)
        path = self.exports_dir / f"scraped_data_{filename_timestamp()}.docx"

        document_xml = self._build_docx_document(records)
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("[Content_Types].xml", self._docx_content_types())
            archive.writestr("_rels/.rels", self._docx_relationships())
            archive.writestr("word/document.xml", document_xml)

        self.logger.info("Exported DOCX to %s", path)
        return path

    def _build_docx_document(self, records) -> str:
        body_parts: list[str] = []

        if not records:
            body_parts.append(self._docx_paragraph("No data exported."))

        for index, record in enumerate(records):
            lines = record.text_content.splitlines() or [record.text_content]
            for line in lines:
                body_parts.append(self._docx_paragraph(line, font_size=22))

            if index < len(records) - 1:
                body_parts.append(self._docx_paragraph(""))

        body_parts.append(
            """
            <w:sectPr>
              <w:pgSz w:w="11906" w:h="16838"/>
              <w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/>
            </w:sectPr>
            """
        )
        body = "".join(body_parts)
        return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:wpc="http://schemas.microsoft.com/office/word/2010/wordprocessingCanvas"
  xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
  xmlns:o="urn:schemas-microsoft-com:office:office"
  xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
  xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"
  xmlns:v="urn:schemas-microsoft-com:vml"
  xmlns:wp14="http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing"
  xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
  xmlns:w10="urn:schemas-microsoft-com:office:word"
  xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
  xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"
  xmlns:wpg="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup"
  xmlns:wpi="http://schemas.microsoft.com/office/word/2010/wordprocessingInk"
  xmlns:wne="http://schemas.microsoft.com/office/word/2006/wordml"
  xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
  mc:Ignorable="w14 wp14">
  <w:body>{body}</w:body>
</w:document>"""

    def _docx_paragraph(self, text: str, bold: bool = False, font_size: int = 22) -> str:
        safe_text = escape(text or "")
        bidi = self._contains_rtl(text)
        paragraph_props = "<w:pPr><w:bidi/></w:pPr>" if bidi else ""
        bold_xml = "<w:b/>" if bold else ""
        rtl_xml = "<w:rtl/>" if bidi else ""
        return f"""
        <w:p>
          {paragraph_props}
          <w:r>
            <w:rPr>{bold_xml}{rtl_xml}<w:sz w:val="{font_size}"/></w:rPr>
            <w:t xml:space="preserve">{safe_text}</w:t>
          </w:r>
        </w:p>
        """

    @staticmethod
    def _contains_rtl(text: str) -> bool:
        return any("\u0590" <= character <= "\u08ff" for character in text)

    @staticmethod
    def _docx_content_types() -> str:
        return """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""

    @staticmethod
    def _docx_relationships() -> str:
        return """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""
