---
name: file-delivery
description: Create, check, and attach requested documents, presentations, videos, spreadsheets, images, and archives to the conversation.
---

# Create and deliver files

Use the actual tools available in the current execution environment; do not infer that writing files is unavailable without checking. For this Podman server, Python has `python-docx`, `python-pptx`, `openpyxl`, `pypdf`, Pillow and ReportLab. LibreOffice can convert office documents to PDF, and FFmpeg creates and inspects video. Python can write HTML, CSV and ZIP without additional packages. These tools may differ when the conversation runs on a separate computer or in a VM: check there instead of assuming the server filesystem is shared.

Save deliverables in the current task's working directory. Inspect each output with a suitable reader (e.g. `python-docx`, `python-pptx`, `pypdf`, `openpyxl`, `ffprobe` or `zipfile`) and check its content, not only that it exists. For Chinese text choose a font with Chinese glyphs, and render a representative page or slide when appearance matters. Do not claim that a file or image is ready or attached until the relevant operation succeeds.

Use the available `attach_file` tool on each completed file and report any failures. If it is not visible, search for `attach_file` in the agents tools; never invent a link to an unverified local or sandbox path. `attach_file` currently accepts PDF, Office formats, MP4, PNG and ZIP, among others, but rejects raw HTML and SVG. For HTML or SVG delivery, preserve the original file(s) inside a ZIP and attach the archive; explain this when delivering. An HTML chat preview, if available, is a separate option and is not proof of a downloadable attachment. Individual files are limited to 100 MiB (images 10 MiB); at most 10 files may be attached in one turn. Do not claim all requested files are attached if any are missing.
