# -*- coding: utf-8 -*-
"""Produtos: carteiras recomendadas (modelo) onshore e offshore, com os produtos de cada classe.

1. Acha a versão mais recente das carteiras modelo da Comdinheiro (ModeloOnCons22, ModeloOffMode17…): maior número
   com cota nos últimos dias.
2. Composição: explode(carteira) no Histórico de Cotação devolve o número-índice de cada ativo; os pesos atuais são
   estimados por mínimos quadrados não negativos nos últimos 90 dias úteis (as carteiras modelo têm pesos fixos, então
   o ajuste é exato: R² = 1).
3. Métricas de cada produto, de cada carteira modelo e dos benchmarks: retorno no mês, no ano, 12, 24 e 36 meses
   (anualizados) e volatilidade de 12 meses.
4. Fundos: cadastro na Comdinheiro (nome, aplicação mínima, taxas, benchmark, cotização de resgate, PL, classe).
5. Classe, status, liquidez e observações: data/produtos_info.enc (planilhas Análises_Produtos e Carteira Recomendada
   Offshore, cifradas) e o mapa de classes do Hub (data/config.enc).

Uso: python tools/atualizar_produtos.py data _base [--se-necessario] [--diag]
Grava <pasta>/produtos.enc (cifrado). Credenciais: COMDINHEIRO_PERF_USER/PASS (ou COMDINHEIRO_USER/PASS).
"""
import datetime as dt
import json
import math
import os
import re
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cripto
import atualizar_monitor as AM
import modelos_comdinheiro as MC

API = "https://api.comdinheiro.com.br/v1/ep1/import-data"
PERFIS = [("Conservador", ["Cons"]), ("Moderado", ["Mode", "Mod"]), ("Arrojado", ["Arro", "Arroj", "Agre", "Agr"])]
INICIO_BUSCA = 45
BENCH = {
    "on": [("CDI", "CDI"), ("JGP Idex CDI", "JGP_IDEXCDI"), ("IRF-M 1+", "ANBIMA_IRFM1%BE"), ("IMA-B", "ANBIMA_IMAB"),
           ("Ibovespa", "IBOV"), ("IFIX", "IFIX"), ("IHFA", "ANBIMA_IHFA"), ("Ouro (GOLD11)", "GOLD11"),
           ("S&P 500 sem câmbio (SPXR11)", "SPXR11"), ("Dólar (PTAX)", "PTAX")],
    "off": [("T-Bill (BIL)", "US:BIL"), ("Treasury 7-10 (IEF)", "US:IEF"), ("Corporate IG (LQD)", "US:LQD"),
            ("High Yield (HYG)", "US:HYG"), ("EM Bonds (EMB)", "US:EMB"), ("S&P 500 (SPY)", "US:SPY"),
            ("Desenvolvidos ex-US (EFA)", "US:EFA"), ("Emergentes (EEM)", "US:EEM"), ("Reits (VNQ)", "US:VNQ"),
            ("Ouro (GLD)", "US:GLD")],
}
BENCH_CLASSE = {
    "on": {"Caixa Pós": "CDI", "Pós Crédito": "JGP Idex CDI", "Pré Fixado": "IRF-M 1+", "Inflação": "IMA-B",
           "Ações Brasil": "Ibovespa", "FII": "IFIX", "Multimercados & PE": "IHFA", "Commodities": "Ouro (GOLD11)",
           "RF Internacional": "CDI", "RV Internacional": "S&P 500 sem câmbio (SPXR11)"},
    "off": {"Cash Equiv <12m": "T-Bill (BIL)", "Government": "Treasury 7-10 (IEF)", "Corporate": "Corporate IG (LQD)",
            "High Yield / EM": "High Yield (HYG)", "US Equities": "S&P 500 (SPY)",
            "Global Equities": "Desenvolvidos ex-US (EFA)", "EM Equities": "Emergentes (EEM)", "Reits": "Reits (VNQ)",
            "HF & PE": "T-Bill (BIL)", "Commodities": "Ouro (GLD)", "Currencies": "T-Bill (BIL)"},
}
# ativos offshore que não estão na planilha da carteira recomendada
NOMES_OFF = {"US4642852044": "iShares Gold Trust (IAU)", "US46137V3574": "Invesco Global Listed Private Equity (PSP)",
             "US78467X1090": "SPDR Dow Jones Industrial Average ETF (DIA)", "VPL": "Vanguard FTSE Pacific ETF (VPL)",
             "CSNDX": "iShares Nasdaq 100 UCITS ETF (CSNDX)", "EIMI": "iShares Core MSCI EM IMI UCITS ETF (EIMI)",
             "KTOS": "Kratos Defense & Security Solutions (KTOS)"}
CLASSE_OFF_EXTRA = {"US4642852044": "Commodities", "US46137V3574": "HF & PE", "US78467X1090": "US Equities",
                    "VPL": "Global Equities", "CSNDX": "US Equities", "EIMI": "EM Equities", "KTOS": "US Equities",
                    "US50077B2079": "US Equities"}


def contas():
    """Conta das carteiras recomendadas (Performances) e, como alternativa, a conta principal."""
    out = []
    for pre in ("COMDINHEIRO_PERF", "COMDINHEIRO"):
        u, p = os.environ.get(pre + "_USER"), os.environ.get(pre + "_PASS")
        if u and p and (u, p) not in out:
            out.append((u, p))
    return out


CONTA = {"i": 0}


def erro_api(e):
    try:
        j = json.loads(e.read().decode("utf-8", "replace"))
        j.pop("meta", None)
        return json.dumps(j, ensure_ascii=False)[:300]
    except Exception:
        return ""


def chamar(url_interna, tentativas=2):
    cs = contas()
    msgs = []
    while CONTA["i"] < len(cs):
        u, p = cs[CONTA["i"]]
        corpo = urllib.parse.urlencode([("username", u), ("password", p), ("URL", url_interna), ("format", "json3")]).encode()
        for t in range(tentativas):
            try:
                req = urllib.request.Request(API, data=corpo, method="POST",
                                             headers={"Content-Type": "application/x-www-form-urlencoded"})
                with urllib.request.urlopen(req, timeout=300) as r:
                    return json.loads(r.read().decode("utf-8", "replace"))
            except urllib.error.HTTPError as e:
                m = erro_api(e)
                msgs.append("%s %s" % (e, m))
                if re.search(r"limit|excede|exceed|cota de uso|usage|quota", m, re.I):
                    print("     conta %d da Comdinheiro sem cota de uso: %s" % (CONTA["i"] + 1, m))
                    CONTA["i"] += 1
                    break
                if e.code == 400:
                    raise RuntimeError("Comdinheiro: %s" % msgs[-1])
                time.sleep(5)
            except Exception as e:
                msgs.append(str(e))
                time.sleep(5)
        else:
            raise RuntimeError("Comdinheiro: %s" % msgs[-1])
    raise RuntimeError("Comdinheiro: nenhuma conta disponível (%s)" % (msgs[-1] if msgs else "sem credenciais"))


def tabelas(j):
    out = []
    for k in sorted((j or {}).get("tables", {}), key=lambda k: int(re.sub(r"\D", "", k) or 0)):
        tb = j["tables"][k]
        ls = [tb[l] for l in sorted(tb, key=lambda l: int(re.sub(r"\D", "", l) or 0))]
        out.append([[ln.get("col%d" % i) for i in range(len(ln))] for ln in ls])
    return out


def num_api(x):
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x or "").replace("%", "").replace("R$", "").strip()
    if not s or s.lower() in ("nd", "-", "n/d"):
        return None
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


# ------------------------------------------------------------------ métricas
def metricas(datas, v):
    """Retornos (mês, ano, 12m, 24m a.a., 36m a.a.) e vol 12m de um número-índice."""
    pts = [(d, x) for d, x in zip(datas, v) if x]
    if len(pts) < 2:
        return None
    dfim, vfim = pts[-1]

    def base(dlim):
        if pts[0][0] > dlim + dt.timedelta(days=5):
            return None
        ant = [x for d, x in pts if d <= dlim]
        return ant[-1] if ant else pts[0][1]

    def ret(dlim, anos=None):
        b = base(dlim)
        if not b:
            return None
        r = vfim / b - 1
        return (1 + r) ** (1 / anos) - 1 if anos else r

    fim_mes_ant = dfim.replace(day=1) - dt.timedelta(days=1)
    fim_ano_ant = dt.date(dfim.year - 1, 12, 31)
    ha = lambda n: dt.date(dfim.year - n, dfim.month, min(dfim.day, 28))
    rs = [x1 / x0 - 1 for (d0, x0), (d1, x1) in zip(pts, pts[1:]) if d1 > ha(1)]
    vol = None
    if len(rs) > 120:
        m = sum(rs) / len(rs)
        vol = math.sqrt(sum((r - m) ** 2 for r in rs) / (len(rs) - 1)) * math.sqrt(252)
    out = {"mes": ret(fim_mes_ant), "ano": ret(fim_ano_ant), "r12": ret(ha(1)), "r24": ret(ha(2), 2),
           "r36": ret(ha(3), 3), "v12": vol}
    out = {k: (round(x, 6) if isinstance(x, float) else x) for k, x in out.items()}
    out["fim"] = dfim.isoformat()
    out["ini"] = pts[0][0].isoformat()
    return out


# ------------------------------------------------------------------ cadastro dos fundos
INDS = ["aplic_min", "taxa_administracao", "taxa_performance", "benchmark", "prazo_conv_resg", "patrimonio", "classe_anbima"]


def cadastro_fundo(cnpj, data_br):
    url = ("ComparaFundos001.php?&datas=" + data_br + "&cnpjs=" + cnpj + "&indicadores=" + "+".join(INDS) +
           "&num_casas=2&pc=nome_fundo&flag_transpor=0&enviar_email=0&mostrar_da=0&op01=tabela"
           "&oculta_cabecalho_sup=0&relat_alias_automatico=cmd_alias_01&order_by=asc")
    try:
        tabs = tabelas(chamar(url, 2))
    except Exception:
        return None
    t = next((t for t in tabs if len(t) > 1 and len(t[0]) >= 4), None)
    if not t:
        return None
    cab = [str(c or "").lower() for c in t[0]]
    l = t[1]

    def col(*chaves):
        for i, c in enumerate(cab):
            if any(k in c for k in chaves) and i < len(l):
                v = l[i]
                return None if v in (None, "", "nd", "-") else str(v).strip()
        return None

    nome = str(l[0]).strip() if l and l[0] else None
    tx = num_api(col("adm"))
    return {"nome": nome, "aplic_min": num_api(col("aplic", "mín", "min")),
            "tx_adm": (tx / 100 if tx is not None else None), "tx_perf": col("perf"),
            "bench": col("bench"), "resgate": resgate_legivel(col("resg", "conv")),
            "pl": num_api(col("patrim", "pl")), "classe_anbima": col("classe")}


def resgate_legivel(s):
    """DC+0029+DU+0001 -> D+29 corridos + D+1 útil."""
    if not s:
        return None
    partes = re.findall(r"(DC|DU)\+0*(\d+)", s)
    if not partes:
        return s
    txt = []
    for tipo, n in partes:
        n = int(n)
        if n == 0 and len(partes) > 1:
            continue
        txt.append("D+0" if n == 0 else "D+%d %s" % (n, ("corridos" if n > 1 else "corrido") if tipo == "DC"
                                                    else ("úteis" if n > 1 else "útil")))
    return " + ".join(txt) if txt else "D+0"


# ------------------------------------------------------------------ classe de cada produto
def cnpj_fmt(d):
    return "%s.%s.%s/%s-%s" % (d[:2], d[2:5], d[5:8], d[8:12], d[12:])


def classe_on(cod, info, cfg):
    if cod in info and info[cod].get("classe"):
        return info[cod]["classe"]
    ac = (cfg.get("onshore") or {}).get("assetClass") or {}
    if re.fullmatch(r"\d{14}", cod) and ac.get(cnpj_fmt(cod)):
        return ac[cnpj_fmt(cod)]
    if ac.get(cod):
        return ac[cod]
    if cod.startswith(("NTNB", "NTNC")):
        return "Inflação"
    if cod.startswith(("NTNF", "LTN")):
        return "Pré Fixado"
    if cod.startswith("LFT") or cod == "CDI":
        return "Caixa Pós"
    if re.fullmatch(r"[A-Z]{4}(3|4|5|6)", cod):
        return "Ações Brasil"
    if re.fullmatch(r"[A-Z0-9]{4}(34|39)", cod):
        return "RV Internacional"
    if re.fullmatch(r"[A-Z]{4}11", cod):
        return "FII"
    return None


def classe_off(cod, info, cfg):
    k = cod.split(":")[-1]
    if k in info and info[k].get("classe"):
        return info[k]["classe"]
    ac = (cfg.get("offshore") or {}).get("assetClass") or {}
    return ac.get(k) or ac.get(cod) or CLASSE_OFF_EXTRA.get(k)


# ------------------------------------------------------------------ principal
def procurar(pre, sigs, alvo, n0=0, sig0=None):
    if n0 and sig0:
        try:
            nome, desde = MC.achar_versao(chamar, tabelas, pre + sig0, n0 + 3, alvo, ate=max(1, n0 - 2))
            if nome:
                return nome, desde
        except Exception as e:
            print("  %s%s: erro ao procurar (%s)" % (pre, sig0, e))
    for sig in sigs:
        try:
            nome, desde = MC.achar_versao(chamar, tabelas, pre + sig, max(INICIO_BUSCA, n0 + 5), alvo)
        except Exception as e:
            print("  %s%s: erro ao procurar (%s)" % (pre, sig, e))
            continue
        if nome:
            return nome, desde
    return None, None


def main():
    sys.stdout.reconfigure(line_buffering=True)
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dados = args[0] if args else "data"
    pasta = args[1] if len(args) > 1 else "_base"
    os.makedirs(pasta, exist_ok=True)
    key = cripto.chave()
    arq = os.path.join(pasta, "produtos.enc")
    ant = cripto.ler(arq, key, None)
    hoje = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=3)).date()
    alvo = AM.dia_util_anterior(hoje)
    if "--se-necessario" in sys.argv and ant and ant.get("ref", "") >= alvo.isoformat():
        print("Produtos já atualizados até %s; nada a fazer." % ant["ref"])
        return
    diag = "--diag" in sys.argv
    info = cripto.ler(os.path.join(dados, "produtos_info.enc"), key, {}) or {}
    cfg = cripto.ler(os.path.join(dados, "config.enc"), key, {}) or {}
    ini = alvo - dt.timedelta(days=3 * 366 + 45)

    saida = {"gerado_em": (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M"),
             "ref": None, "on": {}, "off": {}, "prod": {"on": {}, "off": {}}, "bench": {}, "bench_classe": BENCH_CLASSE,
             "info": {"on": {k: v for k, v in (info.get("on") or {}).items() if k != "produtos"},
                      "off": {k: v for k, v in (info.get("off") or {}).items() if k != "produtos"},
                      "fonte": info.get("fonte")}}
    series = {"on": {}, "off": {}}
    datas_ref = []
    print("Carteiras modelo em %s:" % alvo.strftime("%d/%m/%Y"))
    for uni, pre in (("on", "ModeloOn"), ("off", "ModeloOff")):
        for perfil, sigs in PERFIS:
            ultimo = ((ant or {}).get(uni, {}).get(perfil) or {}).get("modelo") or ""
            m0 = re.match(r"^%s([A-Za-z]+)(\d+)$" % pre, ultimo)
            nome, desde = procurar(pre, sigs, alvo, int(m0.group(2)) if m0 else 0, m0.group(1) if m0 else None)
            if not nome:
                print("  %s %s: nenhuma versão encontrada (%s)" % (uni, perfil, "/".join(pre + s for s in sigs)))
                continue
            try:
                c = MC.composicao(chamar, tabelas, nome, ini, alvo)
            except Exception as e:
                print("  %s: erro na composição (%s)" % (nome, e))
                continue
            soma = sum(c["pesos"].values())
            print("  %s (desde %s): %d ativos no explode, %d com peso · %d dias · R² %s · erro diário %s · soma %.4f" % (
                nome, desde, len(c["cab"]), sum(1 for w in c["pesos"].values() if w > 0.0005), c["dias"],
                c["r2"] and round(c["r2"], 6), c["erro_dia"] and "%.1e" % c["erro_dia"], soma))
            if c.get("fora"):
                print("     fora do ajuste (sem histórico na janela): " + ", ".join(c["fora"]))
            pos = []
            for cab, w in sorted(c["pesos"].items(), key=lambda x: -x[1]):
                if w <= 0.0005:
                    continue
                cod, curto = MC.codigo_legivel(cab)
                series[uni][cod] = (c["datas"], c["series"][cab])
                pos.append({"k": cod, "w": round(w / soma, 6), "curto": curto})
            if diag:
                print("     " + "; ".join("%s %.2f%%" % (p["curto"], 100 * p["w"]) for p in pos))
            if c["datas"]:
                datas_ref.append(c["datas"][-1])
            saida[uni][perfil] = {"modelo": nome, "desde": desde.isoformat() if desde else None,
                                  "r2": c["r2"] and round(c["r2"], 6), "soma": round(soma, 4),
                                  "pos": pos, "m": metricas(c["datas"], c["port"])}
    if not saida["on"] and not saida["off"]:
        raise SystemExit("Nenhuma carteira modelo encontrada na Comdinheiro.")
    saida["ref"] = max(datas_ref).isoformat() if datas_ref else alvo.isoformat()

    # benchmarks (uma consulta por mercado; se falhar, um a um)
    for uni in BENCH:
        cods = [c for _, c in BENCH[uni]]
        res = {}
        try:
            cab, _, ds, cols = MC.consulta(chamar, tabelas, cods, ini, alvo)
            for i, c in enumerate(cods):
                res[c] = metricas(ds, cols[i]) if i < len(cols) else None
        except Exception as e:
            print("Benchmarks %s em lote: %s; tentando um a um" % (uni, e))
            for c in cods:
                try:
                    _, _, ds, cols = MC.consulta(chamar, tabelas, [c], ini, alvo)
                    res[c] = metricas(ds, cols[0]) if cols else None
                except Exception as e2:
                    print("Benchmark %s: erro (%s)" % (c, e2))
        saida["bench"][uni] = [{"nome": n, "cod": c, "m": res.get(c)} for n, c in BENCH[uni]]

    # produtos
    data_br = alvo.strftime("%d/%m/%Y")
    pinfo_on = (info.get("on") or {}).get("produtos") or {}
    pinfo_off = (info.get("off") or {}).get("produtos") or {}
    nfund = 0
    for uni in ("on", "off"):
        for cod, (ds, v) in series[uni].items():
            p = {"m": metricas(ds, v)}
            if uni == "on":
                extra = pinfo_on.get(cod) or {}
                p["classe"] = classe_on(cod, pinfo_on, cfg)
                if not p["classe"] and ":" in cod:  # ativos no exterior dentro da carteira local
                    co = classe_off(cod, pinfo_off, cfg)
                    p["classe"] = ("Commodities" if co == "Commodities" else
                                   "RF Internacional" if co in ("Cash Equiv <12m", "Government", "Corporate", "High Yield / EM")
                                   else "RV Internacional")
                    k2 = cod.split(":")[-1]
                    extra = extra or {"nome": (pinfo_off.get(k2) or {}).get("nome") or NOMES_OFF.get(k2)}
                for k in ("status", "liq", "exp", "obs"):
                    if extra.get(k):
                        p[k] = extra[k]
                if extra.get("nome") and extra["nome"] != cod:
                    p["nome"] = extra["nome"]
                if re.fullmatch(r"\d{14}", cod):
                    p["cnpj"] = cnpj_fmt(cod)
                    velho = (((ant or {}).get("prod") or {}).get("on") or {}).get(cod) or {}
                    if velho.get("cad") and velho.get("cad_em", "") >= (alvo - dt.timedelta(days=7)).isoformat():
                        cad, p["cad_em"] = velho["cad"], velho["cad_em"]
                    else:
                        cad = cadastro_fundo(cod, data_br)
                        p["cad_em"] = alvo.isoformat()
                        nfund += 1 if cad else 0
                    if cad:
                        p["cad"] = cad
                        p["nome"] = p.get("nome") or cad.get("nome")
            else:
                k = cod.split(":")[-1]
                extra = pinfo_off.get(k) or {}
                p["classe"] = classe_off(cod, pinfo_off, cfg)
                p["nome"] = extra.get("nome") or NOMES_OFF.get(k)
                for kk in ("ref", "ticker", "bolsa", "desc", "dados", "lamina"):
                    if extra.get(kk):
                        p[kk] = extra[kk]
                if re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}\d", k):
                    p["isin"] = k
            saida["prod"][uni][cod] = p
    sem = ["%s:%s" % (u, c) for u in ("on", "off") for c, p in saida["prod"][u].items() if not p.get("classe")]
    if sem:
        print("Produtos sem classe: " + ", ".join(sem))
    print("Cadastro consultado para %d fundos (os demais vêm do cache de 7 dias)" % nfund)
    cripto.gravar(arq, saida, key)
    print("Produtos até %s · onshore: %s · offshore: %s" % (
        saida["ref"], ", ".join(v["modelo"] for v in saida["on"].values()) or "-",
        ", ".join(v["modelo"] for v in saida["off"].values()) or "-"))


if __name__ == "__main__":
    main()
