# -*- coding: utf-8 -*-
"""Carteiras modelo da Comdinheiro (carteiras teóricas ModeloOnCons22, ModeloOffModeNN…).

São carteiras teóricas: aparecem no Histórico de Cotação (número-índice), não no Relatório Gerencial. A composição
vem de explode(carteira): o histórico de cada ativo. Os pesos atuais são estimados por mínimos quadrados não
negativos: retorno diário da carteira = soma dos pesos × retorno diário dos ativos, nos últimos dias úteis.
"""
import datetime as dt
import re
import urllib.parse

import numpy as np

PARAMS = ("&pagina=1&d=MOEDA_ORIGINAL&g=0&m=0&info_desejada=numero_indice&retorno=discreto&tipo_data=du_br"
          "&tipo_ajuste=todosajustes&num_casas=8&enviar_email=0&ordem_legenda=1&cabecalho_excel=modo1"
          "&classes_ativos=fklk448oj5v5r&ordem_data=0&rent_acum=rent_acum&minY=&maxY=&deltaY=&preco_nd_ant=0"
          "&base_num_indice=100&flag_num_indice=0&eixo_x=Data&startX=0&max_list_size=20&line_width=2"
          "&titulo_grafico=&legenda_eixoy=&tipo_grafico=line&script=&tooltip=unica")


def _num(x):
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x or "").strip()
    if not s or s.lower() in ("nd", "-"):
        return None
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def consulta(chamar, tabelas, xs, ini, fim):
    """Devolve (cabecalho, meta {cod: (mais_antiga, mais_recente)}, datas, matriz de valores por coluna)."""
    url = ("HistoricoCotacao002.php?&x=" + "+".join(urllib.parse.quote(x, safe=":_()%") for x in xs) +
           "&data_ini=" + ini.strftime("%d%m%Y") + "&data_fim=" + fim.strftime("%d%m%Y") + PARAMS)
    tabs = tabelas(chamar(url))
    meta_t = next((t for t in tabs if t and str(t[0][0]).strip().lower() == "descricao"), None) or \
        next((t for t in tabs if t and len(t) > 1 and "antiga" in str(t[1][0]).lower()), None)
    serie = next((t for t in tabs if t and str(t[0][0]).strip().lower() == "data"), None)
    cab = [str(c).strip() for c in (serie or meta_t or [[]])[0][1:]]
    meta = {}
    if meta_t:
        lin = {str(l[0]).lower(): l[1:] for l in meta_t[1:]}
        ant = next((v for k, v in lin.items() if "antiga" in k), [])
        rec = next((v for k, v in lin.items() if "recente" in k), [])
        for i, c in enumerate(cab):
            meta[c] = (ant[i] if i < len(ant) else None, rec[i] if i < len(rec) else None)
    datas, cols = [], [[] for _ in cab]
    for l in (serie or [])[1:]:
        try:
            d = dt.datetime.strptime(str(l[0]).strip(), "%d/%m/%Y").date()
        except ValueError:
            continue
        datas.append(d)
        for i in range(len(cab)):
            cols[i].append(_num(l[i + 1]) if i + 1 < len(l) else None)
    return cab, meta, datas, cols


def br_date(s):
    try:
        return dt.datetime.strptime(str(s).strip(), "%d/%m/%Y").date()
    except Exception:
        return None


def achar_versao(chamar, tabelas, prefixo, inicio, alvo, ate=1):
    """Maior número N com ModeloXxxN existente e com cota nos últimos 10 dias."""
    nomes = ["%s%d" % (prefixo, n) for n in range(inicio, ate - 1, -1)]
    for k in range(0, len(nomes), 15):  # em lotes: um lote só com nomes inexistentes volta HTTP 400
        lote = nomes[k:k + 15]
        try:
            cab, meta, _, _ = consulta(chamar, tabelas, lote, alvo - dt.timedelta(days=7), alvo)
        except Exception as e:
            print("     %s%d..%s: %s" % (prefixo, inicio - k, lote[-1][len(prefixo):], e))
            if "nenhuma conta" in str(e):
                raise
            continue
        for i, nome in enumerate(lote):
            ant, rec = meta.get(cab[i] if i < len(cab) else nome, (None, None))
            d = br_date(rec)
            if d and d >= alvo - dt.timedelta(days=10):
                return nome, br_date(ant)
    return None, None


def nnls(A, b, iters=3000):
    """Mínimos quadrados não negativos (Lawson-Hanson simplificado via scipy, se houver)."""
    try:
        from scipy.optimize import nnls as _n
        return _n(A, b, maxiter=iters)[0]
    except Exception:
        w = np.zeros(A.shape[1])
        L = np.linalg.norm(A, 2) ** 2 or 1.0
        for _ in range(iters):
            w = np.maximum(0, w - A.T @ (A @ w - b) / L)
        return w


def composicao(chamar, tabelas, nome, ini, alvo, janela=90):
    """Histórico de explode(nome) e da própria carteira; pesos estimados nos últimos `janela` dias úteis."""
    cab, meta, datas, cols = consulta(chamar, tabelas, ["explode(%s)" % nome], ini, alvo)
    cabp, _, datasp, colsp = consulta(chamar, tabelas, [nome], ini, alvo)
    port = dict(zip(datasp, colsp[0] if colsp else []))
    # alinhar e preencher buracos com o último valor
    X = []
    for c in cols:
        ult, v = None, []
        for x in c:
            if x is not None:
                ult = x
            v.append(ult)
        X.append(v)
    p = [port.get(d) for d in datas]
    n = len(datas)
    # ativos com cota no fim do período; ativos que começaram há pouco encurtam a janela (mínimo de 15 dias)
    vivos = [j for j in range(len(cab)) if n and cols[j] and any(x is not None for x in cols[j][-5:])]
    idx = [k for k in range(1, n) if p[k] and p[k - 1]][-janela:]
    for j in vivos:
        prim = next((k for k in range(n) if X[j][k]), n)
        resto = [k for k in idx if k > prim]
        if len(resto) >= 15:
            idx = resto
    ok = [j for j in vivos if all(X[j][k] and X[j][k - 1] for k in idx)]
    fora = [cab[j] for j in vivos if j not in ok]
    A = np.array([[X[j][k] / X[j][k - 1] - 1 for j in ok] for k in idx])
    b = np.array([p[k] / p[k - 1] - 1 for k in idx])
    w = nnls(A, b) if len(idx) > 5 and ok else np.zeros(len(ok))
    fit = A @ w if len(idx) else np.zeros(0)
    res = b - fit
    r2 = 1 - float(np.sum(res ** 2) / np.sum((b - b.mean()) ** 2)) if len(b) > 2 and np.sum((b - b.mean()) ** 2) > 0 else None
    pesos = {cab[j]: float(w[i]) for i, j in enumerate(ok)}
    return {"cab": cab, "meta": meta, "datas": datas, "series": dict(zip(cab, X)), "pesos": pesos,
            "r2": r2, "erro_dia": float(np.std(res)) if len(res) else None, "dias": len(idx),
            "port": p, "fora": fora}


def codigo_legivel(c):
    """Cabeçalho da Comdinheiro -> (código, nome curto)."""
    s = c.strip()
    m = re.match(r"^p(\d{8})/(\d{6})(_unica)?$", s, re.I)
    if m:
        d = m.group(1) + m.group(2)
        return d, "%s.%s.%s/%s-%s" % (d[:2], d[2:5], d[5:8], d[8:12], d[12:])
    m = re.match(r"^(ntnb|ntnf|lft|ltn|ntnc)_\d{8}_(\d{2})(\d{2})(\d{4})$", s, re.I)
    if m:
        meses = "jan fev mar abr mai jun jul ago set out nov dez".split()
        nome = {"ntnb": "NTN-B", "ntnf": "NTN-F", "lft": "LFT", "ltn": "LTN", "ntnc": "NTN-C"}[m.group(1).lower()]
        return s.upper(), "%s %s/%s" % (nome, meses[int(m.group(3)) - 1], m.group(4))
    if s.lower() == "cdi":
        return "CDI", "CDI"
    if ":" in s:
        a, b = s.split(":", 1)
        return a.upper() + ":" + b.upper(), b.upper()
    return s.upper(), s.upper()
