#!/usr/bin/env python3
"""Generate and optionally compile accessible LaTeX/PDF reports for the Lean 4 math catalogs.

Reads `advanced_math_topics_lean4.yaml` and `lean4_math_ecosystem_directory.yaml`,
computes all summary statistics directly from the YAML data, emits LaTeX sources
with `lua-unicode-math` / Luamml MathML tagging support, and optionally compiles
them with `retex --accessible` or `lualatex`.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import re
import subprocess
import sys


ROOT_DIR = Path(__file__).resolve().parent

COV_SRC_CODE = {
    "mathlib4": "ML4",
    "tauceti": "TC",
    "formal_papers": "FP",
    "reservoir": "Res",
    "lean_projects": "LPj",
    "lean_pool": "LPool",
}
MAT_CODE = {
    "library": "lib",
    "completed_project": "comp",
    "blueprint_wip": "wip",
    "paper_hub": "hub",
}
CUR_CODE = {
    "human": "H",
    "ai_reviewed": "AI-R",
    "ai_generated": "AI-G",
}
AX_CODE = {
    "standard_lean": "std",
    "megatheorem_possible": "mega",
    "sorry_wip": "sorry",
}
STAT_CODE = {
    "formalized": "Form.",
    "partial": "Part.",
    "blueprint_wip": "WIP",
    "unformalized": "Unf.",
}
LVL_CODE = {
    "grad": "G",
    "advanced_grad": "AG",
    "research": "R",
}

TEXT_NON_ASCII = {
    "É": r"\'{E}",
    "á": r"\'{a}",
    "ä": r'\"{a}',
    "ç": r"\c{c}",
    "è": r"\`{e}",
    "é": r"\'{e}",
    "ë": r'\"{e}',
    "í": r"\'{\i}",
    "ï": r'\"{\i}',
    "î": r"\^{\i}",
    "ñ": r"\~{n}",
    "ó": r"\'{o}",
    "ô": r"\^{o}",
    "ö": r'\"{o}',
    "ø": r"\o{}",
    "ü": r'\"{u}',
    "ć": r"\'{c}",
    "Č": r"\v{C}",
    "č": r"\v{c}",
    "Ł": r"\L{}",
    "ł": r"\l{}",
    "ń": r"\'{n}",
    "ő": r"\H{o}",
    "ř": r"\v{r}",
    "ś": r"\'{s}",
    "Š": r"\v{S}",
    "š": r"\v{s}",
    "–": "--",
    "—": "---",
    "’": "'",
    "≤": r"$\le$",
    "∞": r"$\infty$",
    "★": r"$\star$",
}
MATH_NON_ASCII = {
    "≤": r"\le ",
    "∞": r"\infty ",
    "’": "'",
    "–": "-",
    "—": "-",
}


def load_yaml(path: Path) -> dict:
    """Load YAML using PyYAML if installed, falling back to Ruby's YAML stdlib."""
    try:
        import yaml  # type: ignore

        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except ImportError:
        pass

    try:
        res = subprocess.run(
            ["ruby", "-ryaml", "-rjson", "-e", "puts JSON.generate(YAML.load_file(ARGV[0]))", str(path)],
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(res.stdout)
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        raise RuntimeError(
            f"Unable to parse {path}: install PyYAML (`pip install pyyaml`) or ensure `ruby` is in PATH."
        ) from exc


def format_date(date_str: str) -> str:
    """Format an ISO YYYY-MM-DD date string cleanly for LaTeX title blocks."""
    try:
        dt = datetime.strptime(date_str.strip(), "%Y-%m-%d")
        return f"{dt.strftime('%B')} {dt.day}, {dt.year}"
    except ValueError:
        return escape_text_chunk(date_str)


def escape_text_chunk(s: str) -> str:
    """Escape plain-text segments for LaTeX."""
    out: list[str] = []
    for ch in s:
        if ch in TEXT_NON_ASCII:
            out.append(TEXT_NON_ASCII[ch])
        elif ch == "&":
            out.append(r"\&")
        elif ch == "%":
            out.append(r"\%")
        elif ch == "#":
            out.append(r"\#")
        elif ch == "_":
            out.append(r"\_")
        elif ch == "~":
            out.append(r"\textasciitilde{}")
        elif ch == "^":
            out.append(r"\textasciicircum{}")
        elif ord(ch) > 127:
            raise ValueError(f"Unhandled non-ASCII char in text: {ch!r} in {s!r}")
        else:
            out.append(ch)
    return "".join(out)


def escape_math_text(s: str) -> str:
    """Escape text while preserving inline `$...$` LaTeX math spans."""
    parts = re.split(r"(\$[^$]+\$)", s)
    out: list[str] = []
    for i, part in enumerate(parts):
        if i % 2 == 1:
            for k, v in MATH_NON_ASCII.items():
                part = part.replace(k, v)
            out.append(part)
        else:
            out.append(escape_text_chunk(part))
    return "".join(out)


def escape_code_token(s: str) -> str:
    """Escape monospace code/module identifiers and add line-break hints."""
    out: list[str] = []
    for i, ch in enumerate(s):
        if i > 0 and s[i - 1].islower() and ch.isupper():
            out.append(r"\allowbreak{}")
        if ch == "_":
            out.append(r"\_\allowbreak{}")
        elif ch == ".":
            out.append(r".\allowbreak{}")
        elif ch == "/":
            out.append(r"/\allowbreak{}")
        elif ch == "&":
            out.append(r"\&")
        elif ch == "%":
            out.append(r"\%")
        elif ch == "#":
            out.append(r"\#")
        elif ch == "$":
            out.append(r"\$")
        elif ch == "{":
            out.append(r"\{")
        elif ch == "}":
            out.append(r"\}")
        elif ch in ("–", "—"):
            out.append("-")
        elif ord(ch) > 127:
            raise ValueError(f"Unhandled non-ASCII char in code: {ch!r} in {s!r}")
        else:
            out.append(ch)
    return "".join(out)


def escape_href_url(url: str) -> str:
    """Escape characters special to LaTeX inside `\\href` URLs."""
    return url.replace("%", r"\%").replace("#", r"\#")


def format_cov_list(covs: list[dict]) -> str:
    """Format a topic's coverage list into hyperlinked monospace badges."""
    if not covs:
        return "---"
    items: list[str] = []
    for cov in covs:
        src = COV_SRC_CODE[cov["source"]]
        label = cov.get("module") or cov.get("decl") or cov.get("package")
        url = escape_href_url(cov["url"])
        tag = f"{MAT_CODE[cov['maturity']]}/{CUR_CODE[cov['curation']]}/{AX_CODE[cov['axiom_status']]}"
        items.append(rf"\textbf{{{src}}} ({tag}): \href{{{url}}}{{\texttt{{{escape_code_token(label)}}}}}")
    return "; ".join(items)


def compute_topics_stats(data: dict) -> dict:
    """Compute domain, level, status, and coverage statistics from topics YAML."""
    levels: Counter[str] = Counter()
    statuses: Counter[str] = Counter()
    maturity: Counter[str] = Counter()
    curation: Counter[str] = Counter()
    axiom_status: Counter[str] = Counter()
    coverage_sources: Counter[str] = Counter()
    domain_stats: list[dict] = []

    total = 0
    subdomains = 0
    topics = data.get("topics", {})

    for dom, submap in topics.items():
        dom_total = 0
        dom_stat: Counter[str] = Counter()
        for _sub, topmap in submap.items():
            subdomains += 1
            for _top, info in topmap.items():
                total += 1
                dom_total += 1
                levels[info["level"]] += 1
                statuses[info["status"]] += 1
                dom_stat[info["status"]] += 1
                for cov in info.get("coverage", []):
                    coverage_sources[cov["source"]] += 1
                    maturity[cov["maturity"]] += 1
                    curation[cov["curation"]] += 1
                    axiom_status[cov["axiom_status"]] += 1
        domain_stats.append(
            {
                "domain": dom,
                "subdomains": len(submap),
                "total": dom_total,
                "formalized": dom_stat["formalized"],
                "partial": dom_stat["partial"],
                "blueprint_wip": dom_stat["blueprint_wip"],
                "unformalized": dom_stat["unformalized"],
            }
        )

    return {
        "domains": len(topics),
        "subdomains": subdomains,
        "total": total,
        "levels": levels,
        "statuses": statuses,
        "maturity": maturity,
        "curation": curation,
        "axiom_status": axiom_status,
        "coverage_sources": coverage_sources,
        "domain_stats": domain_stats,
    }


def compute_ecosystem_stats(data: dict) -> dict:
    """Compute domain, source, kind, and quality-tag statistics from directory YAML."""
    sources: Counter[str] = Counter()
    kinds: Counter[str] = Counter()
    maturity: Counter[str] = Counter()
    curation: Counter[str] = Counter()
    axiom_status: Counter[str] = Counter()
    domain_stats: list[dict] = []

    total = 0
    subdomains = 0
    directory = data.get("directory", {})

    for dom, submap in directory.items():
        dom_total = 0
        dom_src: Counter[str] = Counter()
        for _sub, entmap in submap.items():
            subdomains += 1
            for _name, info in entmap.items():
                total += 1
                dom_total += 1
                sources[info["source"]] += 1
                dom_src[info["source"]] += 1
                kinds[info["kind"]] += 1
                maturity[info["maturity"]] += 1
                curation[info["curation"]] += 1
                axiom_status[info["axiom_status"]] += 1
        domain_stats.append(
            {
                "domain": dom,
                "subdomains": len(submap),
                "total": dom_total,
                "reservoir": dom_src["reservoir"],
                "mathlib4": dom_src["mathlib4"],
                "tauceti": dom_src["tauceti"],
                "formal_papers": dom_src["formal_papers"],
                "lean_projects": dom_src["lean_projects"],
                "lean_pool": dom_src["lean_pool"],
            }
        )

    return {
        "domains": len(directory),
        "subdomains": subdomains,
        "total": total,
        "sources": sources,
        "kinds": kinds,
        "maturity": maturity,
        "curation": curation,
        "axiom_status": axiom_status,
        "domain_stats": domain_stats,
    }


def build_preamble(
    title: str,
    subtitle: str,
    pdf_title: str,
    pdf_subject: str,
    date_display: str,
    *,
    embed_documentmetadata: bool = False,
) -> str:
    """Build LaTeX preamble with LuaLaTeX / Luamml math-tagging support."""
    docmeta = ""
    if embed_documentmetadata:
        docmeta = (
            "\\DocumentMetadata{\n"
            "  lang=en,\n"
            "  pdfversion=2.0,\n"
            "  pdfstandard=ua-2,\n"
            "  tagging=on,\n"
            "  tagging-setup={math/setup=mathml-SE}\n"
            "}\n"
        )

    return docmeta + rf"""\documentclass[11pt,a4paper]{{article}}

\usepackage[margin=0.85in]{{geometry}}
\usepackage{{iftex}}
\usepackage{{amsmath,amsthm,mathtools}}
\ifLuaTeX
  \IfFileExists{{lua-unicode-math.sty}}{{%
    \usepackage{{lua-unicode-math}}%
  }}{{%
    \usepackage{{unicode-math}}%
  }}%
\else
  \usepackage{{amssymb}}
\fi
\usepackage{{microtype}}
\usepackage{{booktabs}}
\usepackage{{longtable}}
\usepackage{{array}}
\usepackage{{enumitem}}
\usepackage{{xcolor}}
\usepackage[colorlinks=true,linkcolor=blue!60!black,citecolor=blue!60!black,urlcolor=blue!60!black]{{hyperref}}
\hypersetup{{
  pdftitle={{{pdf_title}}},
  pdfauthor={{Lean 4 Mathematical Formalization Survey}},
  pdfsubject={{{pdf_subject}}},
  pdflang={{en}}
}}
\setlength{{\emergencystretch}}{{2em}}

\newcommand{{\C}}{{\mathbb{{C}}}}
\newcommand{{\R}}{{\mathbb{{R}}}}
\newcommand{{\Z}}{{\mathbb{{Z}}}}
\newcommand{{\Q}}{{\mathbb{{Q}}}}
\newcommand{{\PP}}{{\mathbb{{P}}}}

\title{{\textbf{{{title}}}\\[0.25em]\large {subtitle}}}
\author{{Lean 4 Mathematical Formalization Survey}}
\date{{{date_display}}}

\begin{{document}}
\maketitle
"""


def build_advanced_tex(
    yaml_path: Path,
    out_dir: Path,
    *,
    embed_documentmetadata: bool = False,
) -> Path:
    """Generate `advanced_math_topics_lean4.tex` from the MSC-2020 topics YAML."""
    data = load_yaml(yaml_path)
    stats = compute_topics_stats(data)
    date_display = format_date(str(data.get("metadata", {}).get("generated_date", "")))
    total = stats["total"]
    form = stats["statuses"]["formalized"]
    pct = (100.0 * form / total) if total else 0.0

    tex = [
        build_preamble(
            "Canonical Graduate \\& Research Mathematics Topics\\\\and Landmark Theorems in Lean 4",
            "MSC-2020 Catalog Companion Report (\\texttt{advanced\\_math\\_topics\\_lean4.yaml})",
            "Canonical Graduate and Research Mathematics Topics and Landmark Theorems in Lean 4",
            "MSC-2020 Graduate and Research Mathematics Formalization Catalog in Lean 4",
            date_display,
            embed_documentmetadata=embed_documentmetadata,
        )
    ]

    tex.append(rf"""\begin{{abstract}}
This report accompanies \texttt{{advanced\_math\_topics\_lean4.yaml}}, a standalone MSC-2020-aligned catalog of \textbf{{{total} canonical graduate and research mathematical topics and landmark theorems}} across \textbf{{{stats['domains']} domains}} and \textbf{{{stats['subdomains']} subdomains}}. Following a reusable-theory and landmark-theorem bar, it excludes elementary undergraduate topics (such as Mathlib4's \texttt{{undergrad.yaml}}), competition problem banks, teaching games, software/zkVM engineering, and statement-only conjectures. Across the catalog, {form} topics are formalized ({pct:.1f}\%), {stats['statuses']['partial']} are partially formalized, {stats['statuses']['blueprint_wip']} are active blueprint WIPs, and {stats['statuses']['unformalized']} remain unformalized. Appendix~\ref{{sec:app1}} lists all {total} entries sectioned by domain.
\end{{abstract}}

\tableofcontents

\section{{Inclusion Bar and Quality Tagging}}
Every topic records \texttt{{level}} (\texttt{{grad}}: {stats['levels']['grad']}, \texttt{{advanced\_grad}}: {stats['levels']['advanced_grad']}, \texttt{{research}}: {stats['levels']['research']}), explicit \texttt{{topic\_sources}}, \texttt{{status}}, and verified \texttt{{coverage}} items tagged along three orthogonal dimensions:
\begin{{itemize}}[leftmargin=!,itemsep=0.2em]
  \item \textbf{{Maturity:}} \texttt{{library}} ({stats['maturity']['library']}), \texttt{{completed\_project}} ({stats['maturity']['completed_project']}), \texttt{{paper\_hub}} ({stats['maturity']['paper_hub']}), \texttt{{blueprint\_wip}} ({stats['maturity']['blueprint_wip']}).
  \item \textbf{{Curation:}} \texttt{{human}} ({stats['curation']['human']}), \texttt{{ai\_reviewed}} ({stats['curation']['ai_reviewed']}), \texttt{{ai\_generated}} ({stats['curation']['ai_generated']}).
  \item \textbf{{Axiom status:}} \texttt{{standard\_lean}} ({stats['axiom_status']['standard_lean']}), \texttt{{megatheorem\_possible}} ({stats['axiom_status']['megatheorem_possible']} in \texttt{{PaperLib}}), \texttt{{sorry\_wip}} ({stats['axiom_status']['sorry_wip']}).
\end{{itemize}}

\section{{Summary by MSC Domain and Coverage Source}}
{{\footnotesize\setlength{{\tabcolsep}}{{4pt}}
\begin{{longtable}}{{@{{}}>{{\raggedright\arraybackslash}}p{{0.44\textwidth}}rrrrrr@{{}}}}
\caption{{Domain breakdown of \texttt{{advanced\_math\_topics\_lean4.yaml}} ({total} topics).}}\\
\toprule
\textbf{{Domain}} & \textbf{{Sub.}} & \textbf{{Total}} & \textbf{{Form.}} & \textbf{{Part.}} & \textbf{{WIP}} & \textbf{{Unf.}} \\
\midrule
\endfirsthead
\toprule
\textbf{{Domain}} & \textbf{{Sub.}} & \textbf{{Total}} & \textbf{{Form.}} & \textbf{{Part.}} & \textbf{{WIP}} & \textbf{{Unf.}} \\
\midrule
\endhead
\bottomrule
\endfoot
""")
    for d in stats["domain_stats"]:
        tex.append(
            rf"{escape_math_text(d['domain'])} & {d['subdomains']} & {d['total']} & "
            rf"{d['formalized']} & {d['partial']} & {d['blueprint_wip']} & {d['unformalized']} \\"
        )
    tex.append(
        rf"\midrule \textbf{{Total}} & \textbf{{{stats['subdomains']}}} & \textbf{{{total}}} & "
        rf"\textbf{{{stats['statuses']['formalized']}}} & \textbf{{{stats['statuses']['partial']}}} & "
        rf"\textbf{{{stats['statuses']['blueprint_wip']}}} & \textbf{{{stats['statuses']['unformalized']}}} \\"
    )
    tex.append(r"\end{longtable}}")

    cs = stats["coverage_sources"]
    tex.append(rf"""
\noindent\textbf{{Coverage source totals across topics:}} \texttt{{mathlib4}} ({cs['mathlib4']}), \texttt{{tauceti}} ({cs['tauceti']}), \texttt{{formal\_papers}} ({cs['formal_papers']}), \texttt{{reservoir}} ({cs['reservoir']}), \texttt{{lean\_pool}} ({cs['lean_pool']}), \texttt{{lean\_projects}} ({cs['lean_projects']}).

\clearpage
\appendix
\section{{Full Catalog of Advanced Topics by Domain}}\label{{sec:app1}}
\noindent\small Abbreviations: \textbf{{Lvl}}: \texttt{{G}}=grad, \texttt{{AG}}=advanced\_grad, \texttt{{R}}=research. \textbf{{Status}}: \texttt{{Form.}}=formalized, \texttt{{Part.}}=partial, \texttt{{WIP}}=blueprint\_wip, \texttt{{Unf.}}=unformalized. \textbf{{Coverage tags}}: \texttt{{ML4}}=mathlib4, \texttt{{TC}}=tauceti, \texttt{{FP}}=formal\_papers, \texttt{{Res}}=reservoir, \texttt{{LPj}}=lean\_projects, \texttt{{LPool}}=lean\_pool; \texttt{{(maturity/curation/axiom)}} with \texttt{{H}}=human, \texttt{{AI-R}}=ai\_reviewed, \texttt{{AI-G}}=ai\_generated, \texttt{{std}}=standard\_lean, \texttt{{mega}}=megatheorem\_possible, \texttt{{sorry}}=sorry\_wip.
""")
    for dom, sm in data["topics"].items():
        dtot = sum(len(tm) for tm in sm.values())
        tex.append(rf"\subsection{{{escape_math_text(dom)} ({dtot} topics)}}")
        tex.append(r"{\scriptsize\setlength{\tabcolsep}{3.5pt}")
        tex.append(
            r"\begin{longtable}{@{} >{\raggedright\arraybackslash}p{0.34\textwidth} c c >{\raggedright\arraybackslash}p{0.52\textwidth} @{}}"
        )
        tex.append(
            r"\toprule \textbf{Topic / Theorem} & \textbf{Lvl} & \textbf{Status} & \textbf{Verified Lean 4 Coverage} \\ \midrule \endfirsthead"
        )
        tex.append(
            r"\multicolumn{4}{@{}l@{}}{\textit{(continued)}} \\ \toprule \textbf{Topic / Theorem} & \textbf{Lvl} & \textbf{Status} & \textbf{Verified Lean 4 Coverage} \\ \midrule \endhead"
        )
        tex.append(
            r"\midrule \multicolumn{4}{@{}r@{}}{\textit{(continued on next page)}} \\ \endfoot \bottomrule \endlastfoot"
        )
        for idx, (sub, tm) in enumerate(sm.items()):
            if idx > 0:
                tex.append(r"\addlinespace[0.3em]")
            tex.append(
                rf"\multicolumn{{4}}{{@{{}}p{{0.98\textwidth}}@{{}}}}{{\textbf{{\textit{{{escape_math_text(sub)}}}}}}} \\"
            )
            for top, info in tm.items():
                tex.append(
                    rf"{escape_math_text(top)} & {LVL_CODE[info['level']]} & {STAT_CODE[info['status']]} & {format_cov_list(info['coverage'])} \\"
                )
        tex.append(r"\end{longtable}}")
    tex.append(r"\end{document}")

    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "advanced_math_topics_lean4.tex"
    out.write_text("\n".join(tex) + "\n", encoding="utf-8")
    print(f"Wrote {out}")
    return out


def build_ecosystem_tex(
    yaml_path: Path,
    out_dir: Path,
    *,
    embed_documentmetadata: bool = False,
) -> Path:
    """Generate `lean4_math_ecosystem_directory.tex` from the ecosystem directory YAML."""
    data = load_yaml(yaml_path)
    stats = compute_ecosystem_stats(data)
    date_display = format_date(str(data.get("metadata", {}).get("generated_date", "")))
    total = stats["total"]
    s = stats["sources"]

    tex = [
        build_preamble(
            "Curated Lean 4 Mathematical Ecosystem Directory",
            "Libraries, Reservoir Packages, Blueprints \\& Hubs (\\texttt{lean4\\_math\\_ecosystem\\_directory.yaml})",
            "Curated Lean 4 Mathematical Ecosystem Directory",
            "Curated Directory of Reusable Lean 4 Mathematical Libraries, Packages, and Hubs",
            date_display,
            embed_documentmetadata=embed_documentmetadata,
        )
    ]

    tex.append(rf"""\begin{{abstract}}
This directory catalogs \textbf{{{total} reusable Lean 4 mathematical libraries, packages, blueprints, and research hubs}} across \textbf{{{stats['domains']} domains}} and \textbf{{{stats['subdomains']} subdomains}}. It filters out teaching games, competition problem banks, software/hardware/zkVM verification, and single-lemma ad hoc repositories, while retaining substantial mathematical packages from Reservoir ({s['reservoir']}), \texttt{{TauCeti}} ({s['tauceti']}), \texttt{{lean\_projects.html}} ({s['lean_projects']}), \texttt{{PaperLib}} ({s['formal_papers']}), \texttt{{lean-pool}} ({s['lean_pool']}), and \texttt{{mathlib4}} ({s['mathlib4']}). Appendix~\ref{{sec:app2}} lists all {total} entries sectioned by domain.
\end{{abstract}}

\tableofcontents

\section{{Ecosystem Composition}}
\begin{{itemize}}[leftmargin=!,itemsep=0.2em]
  \item \textbf{{By kind:}} \texttt{{standalone\_package}} ({stats['kinds']['standalone_package']}), \texttt{{roadmap\_track}} ({stats['kinds']['roadmap_track']}), \texttt{{blueprint\_project}} ({stats['kinds']['blueprint_project']}), \texttt{{core\_library}} ({stats['kinds']['core_library']}), \texttt{{paperlib\_hub}} ({stats['kinds']['paperlib_hub']}), \texttt{{archive\_formalization}} ({stats['kinds']['archive_formalization']}).
  \item \textbf{{By maturity / curation / axioms:}} {stats['maturity']['completed_project']} completed projects, {stats['maturity']['library']} reusable libraries, {stats['maturity']['blueprint_wip']} WIP blueprints, {stats['maturity']['paper_hub']} PaperLib hubs; {stats['curation']['human']} human-curated, {stats['curation']['ai_reviewed']} AI-reviewed, {stats['curation']['ai_generated']} AI-generated; {stats['axiom_status']['standard_lean']} standard Lean, {stats['axiom_status']['sorry_wip']} WIP sorry, {stats['axiom_status']['megatheorem_possible']} megatheorem-possible.
\end{{itemize}}

\section{{Domain Breakdown}}
{{\footnotesize\setlength{{\tabcolsep}}{{4pt}}
\begin{{longtable}}{{@{{}}>{{\raggedright\arraybackslash}}p{{0.36\textwidth}}rrrrrrrr@{{}}}}
\caption{{Directory entries by domain and source ({total} total).}}\\
\toprule
\textbf{{Domain}} & \textbf{{Sub.}} & \textbf{{Tot.}} & \textbf{{Res.}} & \textbf{{ML4}} & \textbf{{TC}} & \textbf{{FP}} & \textbf{{LPj}} & \textbf{{LPool}} \\
\midrule
\endfirsthead
\toprule
\textbf{{Domain}} & \textbf{{Sub.}} & \textbf{{Tot.}} & \textbf{{Res.}} & \textbf{{ML4}} & \textbf{{TC}} & \textbf{{FP}} & \textbf{{LPj}} & \textbf{{LPool}} \\
\midrule
\endhead
\bottomrule
\endfoot
""")
    for d in stats["domain_stats"]:
        tex.append(
            rf"{escape_math_text(d['domain'])} & {d['subdomains']} & {d['total']} & "
            rf"{d['reservoir']} & {d['mathlib4']} & {d['tauceti']} & "
            rf"{d['formal_papers']} & {d['lean_projects']} & {d['lean_pool']} \\"
        )
    tex.append(
        rf"\midrule \textbf{{Total}} & \textbf{{{stats['subdomains']}}} & \textbf{{{total}}} & "
        rf"\textbf{{{s['reservoir']}}} & \textbf{{{s['mathlib4']}}} & \textbf{{{s['tauceti']}}} & "
        rf"\textbf{{{s['formal_papers']}}} & \textbf{{{s['lean_projects']}}} & \textbf{{{s['lean_pool']}}} \\"
    )
    tex.append(r"\end{longtable}}")

    tex.append(r"""
\clearpage
\appendix
\section{Full Lean 4 Ecosystem Directory by Domain}\label{sec:app2}
""")
    for dom, sm in data["directory"].items():
        dtot = sum(len(em) for em in sm.values())
        tex.append(rf"\subsection{{{escape_math_text(dom)} ({dtot} entries)}}")
        tex.append(r"{\scriptsize\setlength{\tabcolsep}{3pt}")
        tex.append(
            r"\begin{longtable}{@{} >{\raggedright\arraybackslash}p{0.25\textwidth} c c >{\raggedright\arraybackslash}p{0.22\textwidth} >{\raggedright\arraybackslash}p{0.28\textwidth} @{}}"
        )
        tex.append(
            r"\toprule \textbf{Project / Hub} & \textbf{Src} & \textbf{Tags} & \textbf{Package / Module} & \textbf{Mathematical Scope} \\ \midrule \endfirsthead"
        )
        tex.append(
            r"\multicolumn{5}{@{}l@{}}{\textit{(continued)}} \\ \toprule \textbf{Project / Hub} & \textbf{Src} & \textbf{Tags} & \textbf{Package / Module} & \textbf{Mathematical Scope} \\ \midrule \endhead"
        )
        tex.append(
            r"\midrule \multicolumn{5}{@{}r@{}}{\textit{(continued on next page)}} \\ \endfoot \bottomrule \endlastfoot"
        )
        for idx, (sub, em) in enumerate(sm.items()):
            if idx > 0:
                tex.append(r"\addlinespace[0.3em]")
            tex.append(
                rf"\multicolumn{{5}}{{@{{}}p{{0.98\textwidth}}@{{}}}}{{\textbf{{\textit{{{escape_math_text(sub)}}}}}}} \\"
            )
            for name, info in em.items():
                src = COV_SRC_CODE[info["source"]]
                tags = f"{MAT_CODE[info['maturity']]}/{CUR_CODE[info['curation']]}/{AX_CODE[info['axiom_status']]}"
                mod_or_pkg = info.get("verified_module") or info["package"]
                stars_str = rf" ($\star${info['stars']})" if "stars" in info else ""
                url = escape_href_url(info["url"])
                tex.append(
                    rf"{escape_math_text(name)}{stars_str} & {src} & {tags} & "
                    rf"\href{{{url}}}{{\texttt{{{escape_code_token(mod_or_pkg)}}}}} & {escape_math_text(info['scope'])} \\"
                )
        tex.append(r"\end{longtable}}")
    tex.append(r"\end{document}")

    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "lean4_math_ecosystem_directory.tex"
    out.write_text("\n".join(tex) + "\n", encoding="utf-8")
    print(f"Wrote {out}")
    return out


def compile_tex(tex_path: Path, *, compiler: str, accessible: bool) -> None:
    """Compile a generated `.tex` file to PDF with `retex` or `lualatex`."""
    if compiler == "retex":
        cmd = ["retex"]
        if accessible:
            cmd.append("--accessible")
        cmd.append(tex_path.name)
        print(f"Running {' '.join(cmd)} in {tex_path.parent}")
        subprocess.run(cmd, cwd=tex_path.parent, check=True)
    elif compiler == "lualatex":
        cmd = ["lualatex", "-interaction=nonstopmode", "-halt-on-error", tex_path.name]
        for pass_idx in (1, 2):
            print(f"Running pass {pass_idx}: {' '.join(cmd)} in {tex_path.parent}")
            subprocess.run(cmd, cwd=tex_path.parent, check=True)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build accessible LaTeX and PDF reports from the general Lean 4 mathematics YAML catalogs."
    )
    parser.add_argument(
        "--catalogs",
        nargs="+",
        choices=["advanced", "ecosystem"],
        default=["advanced", "ecosystem"],
        help="Which catalogs to build (default: advanced ecosystem).",
    )
    parser.add_argument(
        "--topics-yaml",
        type=Path,
        default=ROOT_DIR / "advanced_math_topics_lean4.yaml",
        help="Path to advanced_math_topics_lean4.yaml.",
    )
    parser.add_argument(
        "--ecosystem-yaml",
        type=Path,
        default=ROOT_DIR / "lean4_math_ecosystem_directory.yaml",
        help="Path to lean4_math_ecosystem_directory.yaml.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=ROOT_DIR / "notes",
        help="Output directory for generated .tex (and compiled .pdf) files.",
    )
    parser.add_argument(
        "--compile",
        action="store_true",
        help="Compile generated .tex files into PDFs.",
    )
    parser.add_argument(
        "--compiler",
        choices=["retex", "lualatex"],
        default="retex",
        help="LaTeX compiler to invoke when --compile is passed (default: retex).",
    )
    parser.add_argument(
        "--accessible",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Pass --accessible to retex for tagged PDF/UA-2 + Luamml MathML output (default: true).",
    )
    parser.add_argument(
        "--embed-documentmetadata",
        action="store_true",
        help="Prepend \\DocumentMetadata{...} with mathml-SE tagging for direct lualatex builds.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    generated: list[Path] = []
    if "advanced" in args.catalogs:
        generated.append(
            build_advanced_tex(
                args.topics_yaml,
                args.out_dir,
                embed_documentmetadata=args.embed_documentmetadata,
            )
        )
    if "ecosystem" in args.catalogs:
        generated.append(
            build_ecosystem_tex(
                args.ecosystem_yaml,
                args.out_dir,
                embed_documentmetadata=args.embed_documentmetadata,
            )
        )

    if args.compile:
        for tex_path in generated:
            compile_tex(tex_path, compiler=args.compiler, accessible=args.accessible)

    return 0


if __name__ == "__main__":
    sys.exit(main())
