"""Validate README references and report public project activity without a token."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree


ROOT = Path(__file__).resolve().parents[1]
PROJECTS = ("aps-breach", "signalcheck", "DisplaceOS-GheeKhatam", "radiohai")
OWNED_DOMAINS = {"abhinayps.me", "breach.abhinayps.me", "radiohai.abhinayps.me", "abhinayhoon.github.io"}
DOCUMENTS = ("ACTIVITY_SYSTEM.md", "templates/progress-entry.md", "learning-log/2026/README.md")


def validate_profile():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    references = re.findall(r'\]\(([^)]+)\)|\b(?:src|srcset)="([^"]+)"', readme)
    destinations = {markdown or html for markdown, html in references}
    for destination in sorted(destinations | set(DOCUMENTS)):
        url = urlsplit(destination)
        if url.scheme == "https":
            continue
        if url.scheme or url.netloc:
            raise ValueError(f"Unsupported reference: {destination}")
        if not url.path:
            continue
        path = (ROOT / unquote(url.path)).resolve()
        if not path.is_relative_to(ROOT) or not path.is_file():
            raise ValueError(f"Missing or out-of-repo reference: {destination}")
        if path.suffix == ".svg":
            svg = ElementTree.parse(path).getroot()
            if svg.tag != "{http://www.w3.org/2000/svg}svg" or not svg.get("viewBox"):
                raise ValueError(f"Invalid SVG root or missing viewBox: {path.name}")
            if path.stat().st_size > 20_000:
                raise ValueError(f"Profile SVG exceeds 20 kB: {path.name}")
    return destinations


def fetch(url, *, json_response=False):
    accept = "application/vnd.github+json" if json_response else "*/*"
    request = Request(url, headers={"User-Agent": "aps-labs-profile-check", "Accept": accept})
    with urlopen(request, timeout=8) as response:
        return json.load(response) if json_response else response.status


def write_activity_svg(rows, checked_at):
    namespace = "http://www.w3.org/2000/svg"
    ElementTree.register_namespace("", namespace)

    def tag(name):
        return f"{{{namespace}}}{name}"

    height = 107 + 42 * len(rows)
    svg = ElementTree.Element(tag("svg"), {
        "viewBox": f"0 0 800 {height}", "role": "img", "aria-labelledby": "title desc",
    })
    ElementTree.SubElement(svg, tag("title"), {"id": "title"}).text = "APS LABS public project activity"
    description = "; ".join(f"{project}: {stamp}" for project, stamp in rows)
    ElementTree.SubElement(svg, tag("desc"), {"id": "desc"}).text = (
        f"Last public pushes, by UTC date. {description}. Checked {checked_at}."
    )
    ElementTree.SubElement(svg, tag("rect"), {
        "width": "800", "height": str(height), "fill": "#17191b", "rx": "6",
    })
    labels = ElementTree.SubElement(svg, tag("g"), {
        "font-family": "monospace", "fill": "#f3f0e7", "font-size": "22",
    })

    def label(x, y, value, color="#f3f0e7"):
        text = ElementTree.SubElement(labels, tag("text"), {"x": str(x), "y": str(y), "fill": color})
        text.text = value

    label(26, 39, "PUBLIC PROJECT ACTIVITY", "#d9f163")
    label(26, 70, f"Checked {checked_at}", "#c0c2b7")
    for index, (project, stamp) in enumerate(rows):
        y = 112 + index * 42
        label(26, y, project)
        label(555, y, stamp, "#d9f163" if stamp != "Unavailable" else "#c0c2b7")
    path = ROOT / "build" / "profile-activity.svg"
    path.parent.mkdir(exist_ok=True)
    ElementTree.ElementTree(svg).write(path, encoding="utf-8", xml_declaration=True)


def online_report(destinations):
    checked_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    summary = ["## APS LABS project checks", "", f"Checked {checked_at}.", "", "### Live links", ""]
    offline = []
    for destination in sorted(destinations):
        if urlsplit(destination).netloc not in OWNED_DOMAINS:
            continue
        try:
            summary.append(f"- [Live site]({destination}) returned HTTP {fetch(destination)}")
        except HTTPError as error:
            summary.append(f"- [Live site]({destination}) returned HTTP {error.code}.")
            offline.append(destination)
        except (URLError, TimeoutError) as error:
            summary.append(f"- [Live site]({destination}) could not be reached ({type(error).__name__}).")
            offline.append(destination)

    summary.extend(["", "### Public source activity", "", "| Project | Last push (UTC) |", "| --- | --- |"])
    rows = []
    for project in PROJECTS:
        repository = f"https://github.com/abhinayhoon/{project}"
        try:
            data = fetch(f"https://api.github.com/repos/abhinayhoon/{project}", json_response=True)
            if data.get("private"):
                continue
            stamp = datetime.fromisoformat(data["pushed_at"].replace("Z", "+00:00")).date().isoformat()
        except (URLError, TimeoutError, ValueError, KeyError, TypeError):
            stamp = "Unavailable"
        rows.append((project, stamp))
        summary.append(f"| [{project}]({repository}) | {stamp} |")

    write_activity_svg(rows, checked_at)

    report = "\n".join(summary) + "\n"
    if summary_path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(summary_path).open("a", encoding="utf-8") as output:
            output.write(report)
    print(report)
    if offline:
        raise SystemExit("One or more live project links could not be reached.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true")
    args = parser.parse_args()
    links = validate_profile()
    print(f"Validated {len(links)} README references and required local files.")
    if args.online:
        online_report(links)
