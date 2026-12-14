# -*- coding: utf-8 -*-
"""Produtos: carteiras recomendadas (modelo) onshore e offshore, com os produtos de cada classe.

1. Acha a versão mais recente das carteiras modelo na Comdinheiro (ModeloOnCons22, ModeloOffModeNN…): parte do
   último número conhecido + 5 e desce até achar uma carteira com posições.
2. Lê as posições de cada modelo (Relatório Gerencial, as mesmas variáveis das carteiras dos clientes).
3. Para cada produto, busca o histórico (número-índice diário, 3 anos) e calcula retorno no mês, no ano, 12, 24 e
   36 meses (anualizados) e volatilidade de 12 meses. Títulos em % do CDI usam o CDI.
4. Para fundos, busca o cadastro (aplicação mínima, taxas, benchmark, cotização de resgate, PL, classe ANBIMA).
5. Benchmarks de cada mercado com as mesmas métricas.

Uso: python tools/atualizar_produtos.py data _base [--se-necessario]
Grava <pasta>/produtos.enc (cifrado). Credenciais: COMDINHEIRO_USER / COMDINHEIRO_PASS (ou COMDINHEIRO_PERF_*).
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

API = "https://api.comdinheiro.com.br/v1/ep1/import-data"
PERFIS = [("Conservador", "Cons"), ("Moderado", "Mode"), ("Arrojado", "Arro")]
CONHECIDOS = {"on": {"Cons": 22, "Mode": 22, "Arro": 21}, "off": {"Cons": 40, "Mode": 40, "Arro": 40}}
BENCH = {
    "on": [("CDI", "CDI"), ("JGP Idex CDI", "JGP_IDEXCDI"), ("IRF-M 1+", "ANBIMA_IRFM1%BE"), ("IMA-B", "ANBIMA_IMAB"),
           ("Ibovespa", "IBOV"), ("IFIX", "IFIX"), ("IHFA", "ANBIMA_IHFA"), ("Ouro (GOLD11)", "GOLD11"),
           ("Dólar (PTAX)", "PTAX"), ("S&P 500 (SPY, em US$)", "US:SPY")],
    "off": [("T-Bill", "US:BIL"), ("Government (IEF)", "US:IEF"), ("Corporate (LQD)", "US:LQD"),
            ("High Yield (HYG)", "US:HYG"), ("EM Bond (EMB)", "US:EMB"), ("S&P 500 (SPY)", "US:SPY"),
            ("Equity EAFE (EFA)", "US:EFA"), ("Equity EM (EEM)", "US:EEM"), ("Reits (VNQ)", "US:VNQ"),
            ("HF & PE (PSP)", "US:PSP"), ("Ouro (GLD)", "US:GLD")],
}
# benchmark de cada classe (para "acima do benchmark")
BENCH_CLASSE = {
    "on": {"Caixa Pós": "CDI", "Pós Crédito": "JGP Idex CDI", "Pré Fixado": "IRF-M 1+", "Inflação": "IMA-B",
           "Ações Brasil": "Ibovespa", "FII": "IFIX", "Multimercados & PE": "IHFA", "Commodities": "Ouro (GOLD11)",
           "RV Internacional": "S&P 500 (SPY, em US$)"},
    "off": {"Cash Equiv <12m": "T-Bill", "Government": "Government (IEF)", "Corporate": "Corporate (LQD)",
            "High Yield / EM": "High Yield (HYG)", "Global High Yield / EM": "High Yield (HYG)",
            "US Equities": "S&P 500 (SPY)", "Global Equities": "Equity EAFE (EFA)", "EM Equities": "Equity EM (EEM)",
            "EM  Equities": "Equity EM (EEM)", "Reits": "Reits (VNQ)", "HF & PE": "HF & PE (PSP)",
            "Commodities": "Ouro (GLD)"},
}
FUNDO_TIPOS = {"fundo", "vgbl", "pgbl"}
CONTAS = [(os.environ.get(p + "_USER"), os.environ.get(p + "_PASS")) for p in ("COMDINHEIRO", "COMDINHEIRO_PERF")
          if os.environ.get(p + "_USER")]


def credenciais():
    # as carteiras modelo (teóricas) estão na mesma conta das carteiras recomendadas de Performances
    u = os.environ.get("COMDINHEIRO_PERF_USER") or os.environ.get("COMDINHEIRO_USER")
    p = os.environ.get("COMDINHEIRO_PERF_PASS") or os.environ.get("COMDINHEIRO_PASS")
    return u, p


def chamar(url_interna, tentativas=3):
    u, p = credenciais()
    corpo = urllib.parse.urlencode([("username", u), ("password", p), ("URL", url_interna), ("format", "json3")]).encode()
    err = None
    for t in range(tentativas):
        try:
            req = urllib.request.Request(API, data=corpo, method="POST",
                                         headers={"Content-Type": "application/x-www-form-urlencoded"})
            with urllib.request.urlopen(req, timeout=300) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception as e:
            err = e
            time.sleep(5 * (t + 1))
    raise RuntimeError("Comdinheiro: %s" % err)


def tabelas(j):
    out = []
    for k in sorted((j or {}).get("tables", {}), key=lambda k: int(re.sub(r"\D", "", k) or 0)):
        tb = j["tables"][k]
        ls = [tb[l] for l in sorted(tb, key=lambda l: int(re.sub(r"\D", "", l) or 0))]
        out.append([[ln["col%d" % i] for i in range(len(ln))] for ln in ls])
    return out


# ------------------------------------------------------------------ carteiras modelo
def posicoes_modelo(nome, data_br, off):
    linhas = []
    for pre in CONTAS:
        os.environ["COMDINHEIRO_USER"], os.environ["COMDINHEIRO_PASS"] = pre
        try:
            linhas = AM.consultar(data_br, nome)[1:]
        except Exception:
            linhas = []
        if linhas:
            break
    out = []
    for r in linhas:
        p = AM.linha_para_pos(r)
        if p:
            p["c"] = nome
            p["off"] = off
            out.append(p)
    return out


def achar_modelos(data_br, ant):
    achados, posicoes = {}, {}
    for uni in ("on", "off"):
        pre = "ModeloOn" if uni == "on" else "ModeloOff"
        for perfil, sig in PERFIS:
            ini = max(CONHECIDOS[uni][sig], ((ant or {}).get("numeros", {}).get(uni, {}) or {}).get(sig) or 0) + 5
            for n in range(ini, 0, -1):
                nome = "%s%s%d" % (pre, sig, n)
                ps = posicoes_modelo(nome, data_br, uni == "off")
                if ps:
                    achados.setdefault(uni, {})[sig] = n
                    posicoes.setdefault(uni, {})[perfil] = (nome, ps)
                    print("  %s: %d posições" % (nome, len(ps)))
                    break
            else:
                print("  %s%s: nenhuma versão encontrada" % (pre, sig))
    return achados, posicoes


# ------------------------------------------------------------------ códigos e séries
def codigo(p):
    """Código de histórico na Comdinheiro, ou ('cdi', fator, spread) para títulos em % do CDI, ou None."""
    tk = (p.get("tk") or "").strip()
    t = p.get("t") or ""
    if t in ("caixa", "caixaB", "generico"):
        return None
    m = re.match(r"^(\d{2})\.(\d{3})\.(\d{3})/(\d{4})-(\d{2})", tk)
    if m:
        return "".join(m.groups())
    m = re.match(r"^([\d.,]+)%cdi(?:\+([\d.,]+)%aa)?$", tk, re.I)
    if m:
        f = float(m.group(1).replace(",", ".")) / 100
        s = float(m.group(2).replace(",", ".")) / 100 if m.group(2) else 0.0
        if f == 0 and s == 0:
            return None
        return ("cdi", f, s)
    if re.search(r"ipca", tk, re.I):
        return None
    tk = re.sub(r"\.(pu|pu_ref|pu_med|one_p)\w*$", "", tk)
    if tk.lower().startswith("us:"):
        tk = "US:" + tk[3:]
    if tk.startswith("td"):
        return None
    return tk or None


def historico(codigos, ini, fim):
    """Número-índice diário. Devolve (datas, {código: [valores]}). Colunas na ordem pedida."""
    datas, cols = None, {}
    for i in range(0, len(codigos), 25):
        lote = codigos[i:i + 25]
        url = ("HistoricoCotacao002.php?&x=" + "+".join(urllib.parse.quote(c, safe=":_%") for c in lote) +
               "&data_ini=" + ini.strftime("%d%m%Y") + "&data_fim=" + fim.strftime("%d%m%Y") +
               "&pagina=1&d=MOEDA_ORIGINAL&g=0&m=0&info_desejada=numero_indice&retorno=discreto&tipo_data=du_br"
               "&tipo_ajuste=todosajustes&num_casas=6&enviar_email=0&ordem_legenda=1&cabecalho_excel=modo1"
               "&classes_ativos=fklk448oj5v5r&ordem_data=0&rent_acum=rent_acum&minY=&maxY=&deltaY=&preco_nd_ant=0"
               "&base_num_indice=100&flag_num_indice=0&eixo_x=Data&startX=0&max_list_size=20&line_width=2"
               "&titulo_grafico=&legenda_eixoy=&tipo_grafico=line&script=&tooltip=unica")
        tabs = tabelas(chamar(url))
        serie = next((t for t in tabs if t and str(t[0][0]).strip().lower() == "data"), None)
        if not serie:
            continue
        ds = [dt.datetime.strptime(l[0].strip(), "%d/%m/%Y").date() for l in serie[1:]]
        if datas is None:
            datas = ds
        idx = {d: k for k, d in enumerate(ds)}
        for j, c in enumerate(lote):
            if j + 1 >= len(serie[0]):
                continue
            v = [None] * len(datas)
            for k, d in enumerate(datas):
                if d in idx:
                    v[k] = AM.num(serie[1 + idx[d]][j + 1]) if not isinstance(serie[1 + idx[d]][j + 1], (int, float)) \
                        else float(serie[1 + idx[d]][j + 1])
            cols[c] = v
    return datas or [], cols


def num_api(x):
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


def metricas(datas, v, ref):
    """Retornos (mês, ano, 12m, 24m a.a., 36m a.a.) e vol 12m de um número-índice."""
    pts = [(d, x) for d, x in zip(datas, v) if x is not None and d <= ref]
    if len(pts) < 2:
        return None
    dfim, vfim = pts[-1]

    def em(dlim):
        ant = [x for d, x in pts if d <= dlim]
        return ant[-1] if ant and pts[0][0] <= dlim else None

    def ret(dlim, anos=None):
        b = em(dlim)
        if not b:
            return None
        r = vfim / b - 1
        return (1 + r) ** (1 / anos) - 1 if anos else r

    fim_mes_ant = dfim.replace(day=1) - dt.timedelta(days=1)
    fim_ano_ant = dt.date(dfim.year - 1, 12, 31)
    um = lambda n: dt.date(dfim.year - n, dfim.month, min(dfim.day, 28))
    rs = []
    for (d0, x0), (d1, x1) in zip(pts, pts[1:]):
        if d1 > um(1) and x0:
            rs.append(x1 / x0 - 1)
    vol = None
    if len(rs) > 120:
        m = sum(rs) / len(rs)
        vol = math.sqrt(sum((r - m) ** 2 for r in rs) / (len(rs) - 1)) * math.sqrt(252)
    out = {"mes": ret(fim_mes_ant), "ano": ret(fim_ano_ant), "r12": ret(um(1)), "r24": ret(um(2), 2),
           "r36": ret(um(3), 3), "v12": vol, "fim": dfim.isoformat(), "ini": pts[0][0].isoformat()}
    return {k: (round(x, 6) if isinstance(x, float) else x) for k, x in out.items()}


def indice_cdi(datas, cdi, f, s):
    out, acc, ult = [], 100.0, None
    for x in cdi:
        if x is not None and ult:
            r = (x / ult - 1) * f + ((1 + s) ** (1 / 252) - 1)
            acc *= 1 + r
        if x is not None:
            ult = x
        out.append(acc if ult else None)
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
    t = next((t for t in tabs if len(t) > 1), None)
    if not t:
        return None
    l = t[1]
    g = lambda i: (str(l[i]).strip() if i < len(l) and l[i] not in (None, "", "nd") else None)
    tx = num_api(g(2))
    return {"nome": g(0), "aplic_min": num_api(g(1)), "tx_adm": (tx / 100 if tx is not None else None),
            "tx_perf": g(3), "bench": g(4), "resgate": g(5), "pl": num_api(g(6)), "classe": g(7)}


def resgate_legivel(s):
    """DC+0029+DU+0001 -> D+29 (corridos) + 1 útil."""
    if not s:
        return None
    partes = re.findall(r"(DC|DU)\+0*(\d+)", s)
    if not partes:
        return s
    txt = []
    for tipo, n in partes:
        if int(n) == 0 and len(partes) > 1:
            continue
        txt.append("D+0" if int(n) == 0 else "D+%s %s" % (int(n), "corridos" if tipo == "DC" else "úteis" if int(n) != 1 else "útil"))
    return " + ".join(txt) if txt else "D+0"


# ------------------------------------------------------------------ principal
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
    data_br = alvo.strftime("%d/%m/%Y")
    print("Carteiras modelo em %s:" % data_br)
    if "--diag" in sys.argv:
        import modelos_comdinheiro as MC
        for uni, pre, ini in (("on", "ModeloOn", 30), ("off", "ModeloOff", 45)):
            for perfil, sig in PERFIS:
                nome, desde = MC.achar_versao(chamar, tabelas, pre + sig, ini, alvo)
                print("  %s%s -> %s (desde %s)" % (pre, sig, nome, desde))
                if not nome:
                    continue
                c = MC.composicao(chamar, tabelas, nome, alvo - dt.timedelta(days=200), alvo)
                ws = sorted(c["pesos"].items(), key=lambda x: -x[1])
                print("     %d ativos no explode · %d dias · R² %s · erro diário %s · soma dos pesos %.4f" % (
                    len(c["cab"]), c["dias"], c["r2"] and round(c["r2"], 6), c["erro_dia"] and "%.2e" % c["erro_dia"],
                    sum(c["pesos"].values())))
                print("     " + "; ".join("%s %.2f%%" % (MC.codigo_legivel(k)[1], 100 * v) for k, v in ws if v > 0.0005))
        return
    numeros, modelos = achar_modelos(data_br, ant)
    if not modelos.get("on") and not modelos.get("off"):
        # diagnóstico: o que a Comdinheiro responde para uma carteira modelo conhecida, com cada conta disponível
        for pre in ("COMDINHEIRO", "COMDINHEIRO_PERF"):
            if not os.environ.get(pre + "_USER"):
                continue
            for nome in ("ModeloOnMode22", "ModeloOnCons22"):
                inner = ("RelatorioGerencialCarteiras001.php?&data_analise=" + data_br + "&data_ini=&nome_portfolio=" + nome +
                         "&variaveis=nome_portfolio+ativo+saldo_bruto&filtro=todos&ativo=&filtro_IF=todos&layout=0&layoutB=0")
                corpo = urllib.parse.urlencode([("username", os.environ[pre + "_USER"]), ("password", os.environ[pre + "_PASS"]),
                                                ("URL", inner), ("format", "json3")]).encode()
                try:
                    raw = urllib.request.urlopen(urllib.request.Request(API, data=corpo, method="POST",
                          headers={"Content-Type": "application/x-www-form-urlencoded"}), timeout=120).read().decode("utf-8", "replace")
                except Exception as e:
                    raw = "erro: %s" % e
                try:
                    jj = json.loads(raw); jj.pop("meta", None); raw = json.dumps(jj, ensure_ascii=False)
                except Exception:
                    pass
                print("  [%s] %s -> %s" % (pre, nome, raw[:600]))
        raise SystemExit("Nenhuma carteira modelo encontrada na Comdinheiro.")

    # produtos e códigos
    prods = {}
    saida = {"gerado_em": dt.datetime.now(dt.timezone.utc).astimezone(dt.timezone(dt.timedelta(hours=-3))).strftime("%Y-%m-%dT%H:%M"),
             "ref": alvo.isoformat(), "numeros": numeros, "on": {}, "off": {}, "prod": {}, "bench": {}}
    for uni in ("on", "off"):
        for perfil, (nome, ps) in (modelos.get(uni) or {}).items():
            tot = sum(p["sb"] for p in ps) or 1
            linhas = []
            for p in ps:
                c = codigo(p)
                chave = (("cdi:%g:%g" % (c[1], c[2])) if isinstance(c, tuple) else c) or ("sem:" + p["a"])
                prods.setdefault(chave, {"c": c, "p": p})
                linhas.append({"a": p["a"], "ds": p["ds"], "t": p["t"], "tk": p["tk"], "mc": p["mc"], "lq": p["lq"],
                               "if": p["if"], "w": round(p["sb"] / tot, 6), "k": chave})
            saida[uni][perfil] = {"modelo": nome, "pos": linhas}

    ini = alvo - dt.timedelta(days=3 * 366 + 40)
    cods = sorted({v["c"] for v in prods.values() if isinstance(v["c"], str)})
    bcods = sorted({c for uni in BENCH for _, c in BENCH[uni]} | {"CDI"})
    print("Histórico: %d produtos + %d benchmarks" % (len(cods), len(bcods)))
    datas, cols = historico(cods + [c for c in bcods if c not in cods], ini, alvo)
    for chave, v in prods.items():
        c = v["c"]
        m = None
        if isinstance(c, tuple) and "CDI" in cols:
            m = metricas(datas, indice_cdi(datas, cols["CDI"], c[1], c[2]), alvo)
        elif isinstance(c, str) and c in cols:
            m = metricas(datas, cols[c], alvo)
        saida["prod"][chave] = {"m": m}
    sem = [k for k, v in saida["prod"].items() if not v["m"] and not k.startswith("sem:")]
    if sem:
        print("Sem histórico: " + ", ".join(sem[:30]))
    for uni in BENCH:
        saida["bench"][uni] = [{"nome": n, "cod": c, "m": metricas(datas, cols.get(c) or [], alvo)} for n, c in BENCH[uni]]
    saida["bench_classe"] = BENCH_CLASSE

    # cadastro dos fundos
    n = 0
    for chave, v in prods.items():
        c = v["c"]
        if isinstance(c, str) and re.fullmatch(r"\d{14}", c):
            info = cadastro_fundo(c, data_br)
            if info:
                info["resgate"] = resgate_legivel(info.get("resgate"))
                saida["prod"][chave]["info"] = info
                n += 1
    print("Cadastro de %d fundos" % n)
    cripto.gravar(arq, saida, key)
    print("Produtos: %s · gravado %s" % (", ".join("%s %s" % (u, sorted((saida[u] or {}).keys())) for u in ("on", "off")), arq))


if __name__ == "__main__":
    main()
