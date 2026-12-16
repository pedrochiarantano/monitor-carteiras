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
NOMES_OFF = {"US4642852044": "iShares Gold Trust (IAU)", "US46137V3574": "Invesco S&P 500 Equal Weight ETF (RSP)",
             "US78467X1090": "SPDR Dow Jones Industrial Average ETF (DIA)", "VPL": "Vanguard FTSE Pacific ETF (VPL)",
             "CSNDX": "iShares Nasdaq 100 UCITS ETF (CSNDX)", "EIMI": "iShares Core MSCI EM IMI UCITS ETF (EIMI)",
             "KTOS": "Kratos Defense & Security Solutions (KTOS)"}
CLASSE_OFF_EXTRA = {"US4642852044": "Commodities", "US46137V3574": "US Equities", "US78467X1090": "US Equities",
                    "VPL": "Global Equities", "CSNDX": "US Equities", "EIMI": "EM Equities", "KTOS": "US Equities",
                    "US50077B2079": "US Equities"}


def conta(tipo):
    """perf: conta das carteiras recomendadas (onde estão as carteiras modelo); base: conta principal."""
    pres = ["COMDINHEIRO_PERF", "COMDINHEIRO"] if tipo == "perf" else ["COMDINHEIRO", "COMDINHEIRO_PERF"]
    for pre in pres:
        u, p = os.environ.get(pre + "_USER"), os.environ.get(pre + "_PASS")
        if u and p:
            return u, p
    return None, None


SEM_COTA = set()


def erro_api(e):
    try:
        j = json.loads(e.read().decode("utf-8", "replace"))
        j.pop("meta", None)
        return json.dumps(j, ensure_ascii=False)[:300]
    except Exception:
        return ""


def chamar(url_interna, tipo="base", tentativas=2):
    if tipo in SEM_COTA:
        raise RuntimeError("Comdinheiro: conta %s sem cota de uso neste mês" % tipo)
    u, p = conta(tipo)
    if not u:
        raise RuntimeError("Comdinheiro: sem credenciais")
    corpo = urllib.parse.urlencode([("username", u), ("password", p), ("URL", url_interna), ("format", "json3")]).encode()
    err = None
    for t in range(tentativas):
        try:
            req = urllib.request.Request(API, data=corpo, method="POST",
                                         headers={"Content-Type": "application/x-www-form-urlencoded"})
            with urllib.request.urlopen(req, timeout=300) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            m = erro_api(e)
            err = "%s %s" % (e, m)
            if re.search(r"limite|liberadas|exceed|usage|quota", m, re.I):
                SEM_COTA.add(tipo)
                print("     conta %s da Comdinheiro sem cota de uso: %s" % (tipo, m[:220]))
                break
            if e.code == 400:
                break
            time.sleep(5)
        except Exception as e:
            err = str(e)
            time.sleep(5)
    raise RuntimeError("Comdinheiro: %s" % err)


def chamar_perf(url):
    return chamar(url, "perf")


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
        tabs = tabelas(chamar(url))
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
    return {"nome": nome, "aplic_min": num_api(col("aplic")),
            "tx_adm": (tx / 100 if tx is not None else None), "tx_perf": col("perf"),
            "bench": col("bench"), "resgate": resgate_legivel(col("resg", "conv")),
            "pl": num_api(col("patrim")), "classe_anbima": col("classe")}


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


# classes conferidas com a planilha "Cart Moderada" (Análises de Produtos): o CDI e os ETFs de infraestrutura em CDI
# representam o crédito pós-fixado (LCA/LCI e debêntures incentivadas)
CLASSE_ON_EXTRA = {"CDI": "Pós Crédito", "CDII11": "Pós Crédito", "KNDI11": "Pós Crédito", "BINC11": "Pós Crédito",
                   "IFRI11": "Pós Crédito", "JURO11": "Inflação", "SMAL11": "Ações Brasil", "DIVO11": "Ações Brasil",
                   "BOVA11": "Ações Brasil", "16617768000149": "Ações Brasil", "23565803000199": "Multimercados & PE",
                   "35828684000107": "Multimercados & PE", "SPXR11": "RV Internacional", "USDB11": "RF Internacional"}
NOMES_ON = {"CDI": "LCA / LCI AAA (referência: 89% CDI)"}
# o CDI da carteira modelo representa LCA/LCI AAA, que rendem 89% do CDI
FRACAO_CDI = {"CDI": 0.89}


def fracao_indice(ds, v, f):
    """Número-índice que rende a fração f do retorno diário de v."""
    out, ult, val = [], None, None
    for x in v:
        if x and ult:
            val *= 1 + f * (x / ult - 1)
        elif x and val is None:
            val = 100.0
        out.append(val)
        ult = x or ult
    return ds, out


def classe_on(cod, info, cfg):
    if cod in CLASSE_ON_EXTRA:
        return CLASSE_ON_EXTRA[cod]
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


# ------------------------------------------------------------------ duration (Pré Fixado e Inflação)
TIPO_TIT = {"NTNB": "NTN-B", "NTNF": "NTN-F", "LTN": "LTN", "NTNC": "NTN-C"}
CLASSES_DUR = ("Pré Fixado", "Inflação")


def duracoes_titulos(cods, alvo):
    """Duration de Macaulay (anos de 252 d.u.) dos títulos públicos pela taxa indicativa ANBIMA."""
    import tempfile
    import atualizar_duracoes as AD
    import duracao_fundos as DF
    try:
        ms, d = AD.anbima("ms", alvo)
    except BaseException as e:
        print("Duration dos títulos: arquivo ANBIMA indisponível (%s)" % e)
        return {}, None
    with tempfile.TemporaryDirectory() as tmp:
        f_ms, f_db = os.path.join(tmp, "ms.txt"), os.path.join(tmp, "db.txt")
        open(f_ms, "wb").write(ms)
        open(f_db, "w").close()
        tit, _ = DF.carregar_anbima(f_ms, f_db)
    out = {}
    for c in cods:
        m = re.match(r"^(NTNB|NTNF|LTN|NTNC)_[^_]*_(\d{2})(\d{2})(\d{4})$", c)
        if not m:
            continue
        venc = dt.date(int(m.group(4)), int(m.group(3)), int(m.group(2)))
        try:
            out[c] = round(DF.dur_titulo(TIPO_TIT[m.group(1)], venc, d, tit), 2)
        except Exception as e:
            print("Duration %s: %s" % (c, e))
    return out, d


def duracoes_fundos(dados, key, cfg):
    """Durations dos fundos e ETFs: manuais do Hub (config) e estimadas pela carteira na CVM (duracoes.enc)."""
    out = {}
    for x in cripto.ler(os.path.join(dados, "duracoes.enc"), key, []) or []:
        if x.get("du") is None:
            continue
        for k in (x.get("a"), re.sub(r"\D", "", x.get("cnpj") or "")):
            if k:
                out.setdefault(k, (x["du"], x.get("metodo")))
    for k, v in ((cfg.get("onshore") or {}).get("durManual") or {}).items():
        try:
            out[re.sub(r"\D", "", k) if re.match(r"^\d{2}\.", k) else k] = (float(v), "Duration manual do Hub")
        except (TypeError, ValueError):
            pass
    return out


def duracao_ima(pasta, key):
    """Duration dos índices IMA (ANBIMA, em dias úteis) gravada pelo Monitor de Fundos."""
    f = cripto.ler(os.path.join(pasta, "fundos.enc"), key, {}) or {}
    out = {}
    for k, v in (f.get("duration_ima") or {}).items():
        if not v:
            continue
        v = v * 1000 if v < 100 else v  # "2.372" lido como 2,372: são 2.372 dias úteis
        out[k] = round(v / 252, 2)
    return out


# ------------------------------------------------------------------ principal
# códigos alternativos para buscar o histórico de um produto na conta principal
TICKER_US = {"US4642852044": "IAU", "US46137V3574": "RSP", "US78467X1090": "DIA", "US50077B2079": "KTOS"}
PROXY = {"LFT_X_01092027": "LFT_05012022_01032028"}


def candidatos(k):
    b = k.split(":")[-1]
    if k in PROXY:
        return [PROXY[k]]
    if re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}\d", b):
        c = ["IE:" + b if b.startswith("IE") else k, b]
        if b in TICKER_US:
            c.insert(0, "US:" + TICKER_US[b])
        if b.startswith("XS"):
            c += ["IE:" + b, "US:IBIT"]
        return list(dict.fromkeys(c))
    if k in ("KTOS", "VPL"):
        return ["US:" + k, k]
    if k == "CSNDX":
        return ["CSNDX", "IE:IE00B53SZB19", "US:QQQ"]
    if k == "EIMI":
        return ["EIMI", "IE:IE00BKM4GZ66", "US:IEMG"]
    return [k]


# referência de último caso quando o produto não tem histórico (mesmo índice, outro veículo)
PROXY_ULTIMO = {"IE:IE00B4ND3602": "US:IAU", "IE:IE00B4NCWG09": "US:SLV", "IE:IE00B53SZB19": "US:QQQ",
                "IE:IE00BKM4GZ66": "US:IEMG", "IE:IE00B5BMR087": "US:SPY", "IE:IE00BGSF1X88": "US:SHV",
                "IE:IE00B3VWN518": "US:IEF", "IE:IE00B1FZSC47": "US:TIP", "IE:IE00BYXYYJ35": "US:LQD",
                "IE:IE00BZ17CN18": "US:SHYG", "IE:IE00BYXYYK40": "US:EMB", "IE:IE00BDS67326": "US:EMLC",
                "IE:IE0006WW1TQ4": "US:EFA", "IE:IE00BM67HT60": "US:VGT", "IE:IE000MLMNYS0": "US:RSP",
                "IE:IE000YYE6WK5": "US:ITA", "IE:IE000I8KRLL9": "US:SOXX", "IE:IE00BFM6T921": "US:VNQ",
                "IE:IE00BF3NC260": "US:HYG", "XS:XS2940466316": "US:IBIT"}


def series_por_codigo(cods, ini, alvo):
    """Histórico (número-índice) de cada produto pela conta principal, testando códigos alternativos."""
    achadas, pend = {}, {k: candidatos(k) + ([PROXY_ULTIMO[k]] if k in PROXY_ULTIMO else []) for k in cods}
    usado = {}
    for rodada in range(4):
        lote = {k: c[rodada] for k, c in pend.items() if k not in achadas and rodada < len(c)}
        if not lote:
            break
        itens = list(lote.items())
        for i in range(0, len(itens), 25):
            parte = itens[i:i + 25]
            try:
                cab, _, ds, cols = MC.consulta(chamar, tabelas, [c for _, c in parte], ini, alvo)
            except Exception as e:
                print("     lote de históricos: %s" % str(e)[:200])
                continue
            for j, (k, _) in enumerate(parte):
                if j < len(cols) and len(set(x for x in cols[j][-260:] if x)) > 20:  # série viva, não só preço repetido
                    usado[k] = parte[j][1]
                    ult, v = None, []
                    for x in cols[j]:
                        ult = x if x else ult
                        v.append(ult)
                    achadas[k] = (ds, v)
    return achadas, usado


def carteira_estimada(pos, series):
    ws = [(p["w"], series[p["k"]]) for p in pos if p["k"] in series]
    if not ws:
        return [], []
    datas = sorted(set(d for _, (ds, _) in ws for d in ds))
    idx = []
    for w, (ds, v) in ws:
        mp = dict(zip(ds, v))
        ult, col = None, []
        for d in datas:
            ult = mp.get(d) or ult
            col.append(ult)
        idx.append((w, col))
    port, val = [], 100.0
    for t in range(len(datas)):
        if t:
            num = den = 0.0
            for w, col in idx:
                if col[t] and col[t - 1]:
                    num += w * (col[t] / col[t - 1] - 1)
                    den += w
            val *= 1 + (num / den if den else 0)
        port.append(val)
    return datas, port


def procurar(pre, sigs, alvo, n0=0, sig0=None):
    if n0 and sig0:
        try:
            nome, desde = MC.achar_versao(chamar_perf, tabelas, pre + sig0, n0 + 3, alvo, ate=max(1, n0 - 2))
            if nome:
                return nome, desde
        except Exception as e:
            print("  %s%s: erro ao procurar (%s)" % (pre, sig0, e))
    for sig in sigs:
        if "perf" in SEM_COTA:
            break
        try:
            nome, desde = MC.achar_versao(chamar_perf, tabelas, pre + sig, max(INICIO_BUSCA, n0 + 5), alvo)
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
    # a conta das carteiras modelo tem limite mensal de páginas: na rotina diária, só uma vez por semana
    if "--se-necessario" in sys.argv and ant and ant.get("gerado_em", "")[:10] >= (hoje - dt.timedelta(days=6)).isoformat():
        print("Produtos atualizados em %s; a próxima atualização automática é semanal." % ant["gerado_em"][:10])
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
            vv = ((ant or {}).get(uni, {}).get(perfil) or {})
            ultimo = (vv.get("modelo") or "") if vv.get("fonte") in ("comdinheiro", "semente") else ""
            m0 = re.match(r"^%s([A-Za-z]+)(\d+)$" % pre, ultimo)
            nome, desde = procurar(pre, sigs, alvo, int(m0.group(2)) if m0 else 0, m0.group(1) if m0 else None)
            if not nome:
                print("  %s %s: nenhuma versão encontrada (%s)" % (uni, perfil, "/".join(pre + s for s in sigs)))
                continue
            try:
                c = MC.composicao(chamar_perf, tabelas, nome, ini, alvo)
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
                pos.append({"k": cod, "w": round(w / soma if soma >= 0.995 else w, 6), "curto": curto})
            if diag:
                print("     " + "; ".join("%s %.2f%%" % (p["curto"], 100 * p["w"]) for p in pos))
            if c["datas"]:
                datas_ref.append(c["datas"][-1])
            if soma < 0.995:
                pos.append({"k": "_resto", "w": round(1 - soma, 6), "curto": "Não identificado"})
            saida[uni][perfil] = {"fonte": "comdinheiro", "lido_em": alvo.isoformat(), "modelo": nome, "desde": desde.isoformat() if desde else None,
                                  "r2": c["r2"] and round(c["r2"], 6), "soma": round(soma, 4),
                                  "pos": pos, "m": metricas(c["datas"], c["port"])}
    # carteiras que não puderam ser lidas agora: última composição conhecida (arquivo anterior ou semente cifrada)
    semente = cripto.ler(os.path.join(dados, "produtos_pesos.enc"), key, {}) or {}
    faltam = {}
    for uni in ("on", "off"):
        for perfil, _ in PERFIS:
            if perfil in saida[uni]:
                continue
            velho = ((ant or {}).get(uni) or {}).get(perfil)
            sem = (semente.get(uni) or {}).get(perfil)
            base = velho if velho and velho.get("pos") and velho.get("fonte") == "comdinheiro" else sem
            if not base:
                continue
            pos = [dict(p) for p in base["pos"]]
            soma = sum(p["w"] for p in pos if p["k"] != "_resto")
            if soma < 0.995 and not any(p["k"] == "_resto" for p in pos):
                pos.append({"k": "_resto", "w": round(1 - soma, 6)})
            saida[uni][perfil] = {"fonte": "anterior" if base is velho else "semente",
                                  "lido_em": base.get("lido_em") or "2026-12-14", "modelo": base.get("modelo"),
                                  "desde": base.get("desde"), "pos": pos}
            for p in pos:
                if p["k"] != "_resto" and p["k"] not in series[uni]:
                    faltam.setdefault(uni, set()).add(p["k"])
            print("  %s %s: composição de %s (%s, lida em %s)" % (uni, perfil, saida[uni][perfil]["fonte"], base.get("modelo"),
                                                                  saida[uni][perfil]["lido_em"]))
    for uni, cods in faltam.items():
        achadas, usado = series_por_codigo(sorted(cods), ini, alvo)
        series[uni].update(achadas)
        for k, c in usado.items():
            if k in PROXY_ULTIMO and c == PROXY_ULTIMO[k]:
                PROXY[k] = c
        sem_dado = sorted(set(cods) - set(achadas))
        print("  Histórico de %d de %d produtos %s pela conta principal%s" % (
            len(achadas), len(cods), uni, (" · sem histórico: " + ", ".join(sem_dado)) if sem_dado else ""))
    for k, f in FRACAO_CDI.items():
        if k in series["on"]:
            series["on"][k] = fracao_indice(*series["on"][k], f)
    # carteira estimada (pesos fixos, rebalanceamento diário) para as composições não lidas agora
    for uni in ("on", "off"):
        for perfil, v in saida[uni].items():
            if v.get("m") is not None or not v.get("pos"):
                continue
            ds, port = carteira_estimada(v["pos"], series[uni])
            v["m"] = metricas(ds, port)
            v["estimada"] = True
            if ds:
                datas_ref.append(ds[-1])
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
        usados = set(p["k"] for v in saida[uni].values() for p in v.get("pos", []))
        for cod in sorted(usados):
            if cod == "_resto":
                saida["prod"][uni][cod] = {"nome": "Não identificado na composição", "classe": "Outros",
                                           "obs": "Parte da carteira modelo sem histórico na janela de estimação dos pesos"}
                continue
            ds, v = series[uni].get(cod, ([], []))
            p = {"m": metricas(ds, v)}
            if cod in PROXY:
                p["proxy"] = PROXY[cod]
            if p["m"] and p["m"].get("r12") == 0 and p["m"].get("v12") in (0, None):
                p["m"] = None  # preço parado: sem histórico confiável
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
                if cod in NOMES_ON:
                    p["nome"] = NOMES_ON[cod]
                if re.fullmatch(r"\d{14}", cod):
                    p["cnpj"] = cnpj_fmt(cod)
                    velho = (((ant or {}).get("prod") or {}).get("on") or {}).get(cod) or {}
                    if velho.get("cad") and velho.get("cad_v") == 2 and velho.get("cad_em", "") >= (alvo - dt.timedelta(days=7)).isoformat():
                        cad, p["cad_em"], p["cad_v"] = velho["cad"], velho["cad_em"], 2
                    else:
                        cad = cadastro_fundo(cod, data_br)
                        p["cad_em"], p["cad_v"] = alvo.isoformat(), 2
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
    # sem cota na Comdinheiro: mantém os retornos da última atualização em vez de apagá-los
    mantidos = 0
    for uni in ("on", "off"):
        velhos = ((ant or {}).get("prod") or {}).get(uni) or {}
        for c, p in saida["prod"][uni].items():
            if p.get("m") is None and (velhos.get(c) or {}).get("m"):
                p["m"], p["m_antigo"] = velhos[c]["m"], True
                mantidos += 1
        for perfil, v in saida[uni].items():
            vv = ((ant or {}).get(uni) or {}).get(perfil) or {}
            if v.get("m") is None and vv.get("m"):
                v["m"] = vv["m"]
        bv = {b["nome"]: b for b in ((ant or {}).get("bench") or {}).get(uni, [])}
        for b in saida["bench"].get(uni, []):
            if b.get("m") is None and (bv.get(b["nome"]) or {}).get("m"):
                b["m"] = bv[b["nome"]]["m"]
    if mantidos:
        print("Retornos mantidos da atualização anterior para %d produtos (Comdinheiro sem cota)" % mantidos)
        if ant and ant.get("ref") and mantidos >= sum(len(saida["prod"][u]) for u in ("on", "off")) - 2:
            saida["ref"] = ant["ref"]
    # duration dos produtos de Pré Fixado e Inflação
    alvos = [c for c, p in saida["prod"]["on"].items() if p.get("classe") in CLASSES_DUR]
    dtit, d_ms = duracoes_titulos(alvos, alvo)
    dfun = duracoes_fundos(dados, key, cfg)
    for c in alvos:
        p = saida["prod"]["on"][c]
        if c in dtit:
            p["dur"], p["dur_fonte"] = dtit[c], "Taxa indicativa ANBIMA de %s" % d_ms.strftime("%d/%m/%Y")
        elif c in dfun:
            p["dur"], p["dur_fonte"] = round(dfun[c][0], 2), dfun[c][1]
    print("Duration: %d de %d produtos de Pré Fixado e Inflação%s" % (
        sum(1 for c in alvos if "dur" in saida["prod"]["on"][c]), len(alvos),
        "".join(" · sem duration: " + ", ".join(f) for f in [[c for c in alvos if "dur" not in saida["prod"]["on"][c]]] if f)))
    ima = duracao_ima(pasta, key)
    for b in saida["bench"].get("on", []):
        if b["nome"] == "IMA-B" and ima.get("IMA-B"):
            b["dur"] = ima["IMA-B"]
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
