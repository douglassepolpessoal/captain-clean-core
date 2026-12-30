"""Captain Clean Core - package scan, official successors, prioritization and report."""
import csv
import re
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

import requests
from sap_mcp import mcp, _req, check_clean_core

RELEASE_URL = ("https://raw.githubusercontent.com/SAP/abap-atc-cr-cv-s4hc/"
               "main/src/objectReleaseInfoLatest.json")
PATHS = {"PROG/P": "programs/programs", "PROG/I": "programs/includes",
         "CLAS/OC": "oo/classes", "INTF/OI": "oo/interfaces", "DDLS/DF": "ddic/ddl/sources"}
REPORT_DIR = Path(__file__).resolve().parent  # pasta do projeto, onde o .gitignore cobre o relatório
HOURS = {"B": 1, "C": 3, "D": 8}  # estimativa inicial: calibre com sua experiência
PENALTY = {"B": 5, "C": 15, "D": 30}
UNVERIFIED = "?"  # nível informativo: não altera score nem horas
SAP_INCLUDE = re.compile(r"LSVIM", re.I)  # includes padrão da SM30 (manutenção de tabela)

TEXTS = {
    "en": {
        "title": "Clean Core Report", "analyzed": "Objects analyzed", "score": "Average score",
        "effort": "Estimated effort", "heuristic": "heuristic",
        "unverified": "Unverified tables/CDS", "excluded": "SAP standard includes excluded (LSVIM*)",
        "skipped": "Not analyzed", "errors": "SAP error messages", "backlog": "Prioritized backlog",
        "columns": "| Object | Score | Hours | Executions |", "findings": "Findings",
        "access": "Access to table/CDS {}", "no_successor": "No successor listed",
        "not_verified": "Not verified: {}",
        "not_found": "Not found in the Cloudification Repository; check the API State in ADT",
        "read_error": "error", "none": "No objects analyzed.", "saved": "Report saved to {}",
    },
    "pt": {
        "title": "Relatório Clean Core", "analyzed": "Objetos analisados", "score": "Score médio",
        "effort": "Esforço estimado", "heuristic": "heurística",
        "unverified": "Tabelas/CDS não verificadas",
        "excluded": "Includes padrão SAP excluídos (LSVIM*)",
        "skipped": "Não analisados", "errors": "Mensagens de erro do SAP",
        "backlog": "Backlog priorizado",
        "columns": "| Objeto | Score | Horas | Execuções |", "findings": "Achados",
        "access": "Acesso à tabela/CDS {}", "no_successor": "Sem sucessor informado",
        "not_verified": "Não verificada: {}",
        "not_found": "Não encontrada no Cloudification Repository; confira o API State no ADT",
        "read_error": "erro", "none": "Nenhum objeto analisado.", "saved": "Relatório salvo em {}",
    },
}

# Tradução dos textos de CHECKS (sap_mcp.py), que são escritos em inglês
CHECKS_PT = {
    "Native SQL": "SQL nativo",
    "Use Open SQL / CDS": "Use Open SQL / CDS",
    "Kernel call": "Chamada de kernel",
    "Use released class/API": "Use uma classe/API liberada",
    "SYSTEM-CALL": "SYSTEM-CALL",
    "Remove": "Remova",
    "Enhancement implementation": "Implementação de enhancement",
    "Use released BAdI / key user extensibility":
        "Use uma BAdI liberada / extensibilidade key user",
    "Direct write on standard table": "Gravação direta em tabela padrão",
    "Use released BAPI / RAP BO": "Use uma BAPI liberada / RAP BO",
    "Possibly unreleased function module": "Módulo de função possivelmente não liberado",
    "Check release state in Cloudification Repository":
        "Verifique o status de liberação no Cloudification Repository",
    "Classic BAPI": "BAPI clássica",
    "OK on-premise; prefer RAP BO / released API": "OK on-premise; prefira RAP BO / API liberada",
}


@lru_cache(maxsize=1)
def _release_info() -> dict:
    r = requests.get(RELEASE_URL, timeout=120)
    r.raise_for_status()
    # CDS entram pelo objectKey: é o nome usado no SELECT
    return {o["objectKey"] if o["objectType"] == "CDS_STOB" else o["tadirObjName"]: o
            for o in r.json()["objectReleaseInfo"]
            if o["tadirObject"] == "TABL" or o["objectType"] == "CDS_STOB"}


@mcp.tool()
def official_successor(table: str) -> dict:
    """Release state and successors of a table in SAP's Cloudification Repository (S/4HANA Cloud)."""
    return _release_info().get(table.upper(), {"info": "Not found in the official repository."})


def _nodes(parent_type: str, name: str) -> list:
    r = _req("POST", "/sap/bc/adt/repository/nodestructure",
             params={"parent_type": parent_type, "parent_name": name.upper()})
    r.raise_for_status()
    return [(n.findtext("OBJECT_TYPE"), n.findtext("OBJECT_NAME"))
            for n in ET.fromstring(r.content).iter("SEU_ADT_REPOSITORY_OBJ_NODE")
            if n.findtext("OBJECT_NAME")]


def _uris(kind: str, name: str) -> list:
    """Return (object label, source URIs) pairs."""
    q = quote(name.lower(), safe="")
    if kind == "FUGR/F":
        sub = {"FUGR/FF": "fmodules", "FUGR/I": "includes"}
        return [(f"{name}/{child}", [f"/sap/bc/adt/functions/groups/{q}/{sub[t]}/"
                                     f"{quote(child.lower(), safe='')}/source/main"])
                for t, child in _nodes(kind, name) if t in sub]
    if kind not in PATHS:
        return []
    base = f"/sap/bc/adt/{PATHS[kind]}/{q}"
    uris = [f"{base}/source/main"]
    if kind == "CLAS/OC":
        uris += [f"{base}/includes/{i}" for i in ("definitions", "implementations", "macros")]
    return [(name, uris)]


def _strip(source: str, cds: bool = False) -> str:
    """Uppercase source without comments and literals."""
    if cds:
        source = re.sub(r"'(?:\\.|[^'\\])*'|/\*.*?\*/|//[^\n]*|--[^\n]*", " ", source, flags=re.S)
        return source.upper()
    lines = (l for l in source.splitlines() if not l.startswith("*"))
    return "\n".join(re.sub(r"""'(?:[^']|'')*'|`(?:[^`]|``)*`|\|(?:\\.|[^|\\])*\||".*""", " ", l)
                     for l in lines).upper()


def _tables(code: str) -> list:
    return re.findall(r"\b(?:FROM|JOIN)\s+([A-Z/][A-Z0-9_/]*)", code)


def _analyze(source: str, language: str = "en", cds: bool = False) -> list:
    t = TEXTS[language]
    tr = CHECKS_PT if language == "pt" else {}
    findings = [{**f, "issue": tr.get(f["issue"], f["issue"]), "fix": tr.get(f["fix"], f["fix"])}
                for f in check_clean_core(source)["findings"]
                if not f["issue"].startswith("Direct access")]
    code = _strip(source, cds)
    info = _release_info()
    for table in _tables(code):
        if table in info and info[table]["state"] != "released":
            succ = ", ".join(s["tadirObjName"] for s in info[table].get("successors", []))
            findings.append({"level": "C", "issue": t["access"].format(table),
                             "fix": succ or t["no_successor"]})
    # Só em SELECT: em "MODIFY x FROM ls" o nome após FROM é uma variável
    selects = [code] if cds else [c for c in code.split(".") if re.search(r"\bSELECT\b", c)]
    names = dict.fromkeys(n for c in selects for n in _tables(c))
    findings += [{"level": UNVERIFIED, "issue": t["not_verified"].format(n), "fix": t["not_found"]}
                 for n in names if n not in info and not n.startswith("HIERARCHY")]
    return findings


def _load_usage(path: str) -> dict:
    """CSV 'objeto;execucoes' (ex.: export do SCMON)."""
    if not path:
        return {}
    with open(path, encoding="utf-8-sig") as f:
        return {r[0].upper(): int(r[1]) for r in csv.reader(f, delimiter=";")
                if len(r) > 1 and r[1].isdigit()}


@mcp.tool()
def scan_package(package: str, usage_csv: str = "", language: str = "en") -> str:
    """Scan an ABAP package and write an executive Clean Core report.
    language: report language, "en" (default) or "pt" (Portuguese)."""
    language = language.strip().lower()
    if language not in TEXTS:
        raise ValueError(f"Unsupported language '{language}'. Use: {', '.join(TEXTS)}.")
    t = TEXTS[language]
    usage = _load_usage(usage_csv)
    rows, skipped, errors, excluded = [], [], [], 0
    for kind, name in _nodes("DEVC/K", package):
        if not kind:  # o SAP devolve mensagens de erro como nós sem tipo
            errors.append(name.strip())
            continue
        try:
            targets = _uris(kind, name)
            if not targets:
                skipped.append(f"{kind} {name}")
            for label, uris in targets:
                if SAP_INCLUDE.match(label.split("/")[-1]):
                    excluded += 1
                    continue
                parts = []
                for i, uri in enumerate(uris):
                    r = _req("GET", uri)
                    if r.ok:
                        parts.append(r.text)
                    elif i == 0 or r.status_code != 404:
                        raise RuntimeError(r.status_code)
                found = _analyze("\n".join(parts), language, cds=kind == "DDLS/DF")
                score = max(0, 100 - sum(PENALTY.get(f["level"], 0) for f in found))
                hours = sum(HOURS.get(f["level"], 0) for f in found)
                used = usage.get(label.split("/")[-1].upper(), 0) if usage else None
                rows.append((label, score, hours, used, found))
        except Exception as e:
            skipped.append(f"{kind} {name} ({t['read_error']}: {e})")

    if not rows:
        return (f"{t['none']} {t['skipped']}: {skipped}. {t['errors']}: {errors}. "
                f"{t['excluded']}: {excluded}")

    # mais usados primeiro; em seguida, pior score e menor esforço
    rows.sort(key=lambda x: (-(x[3] or 0), x[1], x[2]))
    unverified = {f["issue"] for r in rows for f in r[4] if f["level"] == UNVERIFIED}
    summary = [f"# {t['title']} - {package.upper()}", "",
               f"- {t['analyzed']}: {len(rows)}",
               f"- {t['score']}: {sum(r[1] for r in rows) / len(rows):.0f}/100",
               f"- {t['effort']}: {sum(r[2] for r in rows)} h ({t['heuristic']})",
               f"- {t['unverified']}: {len(unverified)}",
               f"- {t['excluded']}: {excluded}",
               f"- {t['skipped']}: {len(skipped)}",
               f"- {t['errors']}: {len(errors)}"]
    out = summary + ["", f"## {t['backlog']}", "", t["columns"], "|---|---|---|---|"]
    out += [f"| {n} | {s} | {h} | {'-' if u is None else u} |" for n, s, h, u, _ in rows]
    out += ["", f"## {t['findings']}"]
    for name, *_, found in rows:
        if found:
            out += ["", f"### {name}"]
            out += [f"- **{f['level']}** {f['issue']}: {f['fix']}" for f in found]
    out += ["", f"## {t['skipped']}", ""] + [f"- {s}" for s in skipped]
    if errors:
        out += ["", f"## {t['errors']}", ""] + [f"- {e}" for e in errors]

    path = REPORT_DIR / f"cleancore_{re.sub(r'[^A-Za-z0-9]', '_', package)}.md"
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out))
    return t["saved"].format(path) + "\n\n" + "\n".join(summary)


if __name__ == "__main__":
    mcp.run()
