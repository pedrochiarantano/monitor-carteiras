# -*- coding: utf-8 -*-
"""
Asset Allocation (Simulação): séries diárias das classes de ativos, local (BRL) e offshore (USD).

Base histórica: as planilhas AssetAllocationBR / AssetAllocationGL (índices da Quantum Axis, retornos diários
de 31/12/2007 a 30/11/2023), guardadas cifradas em data/aa_base.enc junto com as bandas por perfil e os
retornos esperados. Depois do corte, os retornos vêm do Histórico de Cotação da Comdinheiro:

  local:    CDI, Idex-CDI JGP, IRF-M 1+, IMA-B, Ibovespa, IFIX, IHFA (os mesmos índices da planilha) e,
            para as classes internacionais, ETFs em dólar convertidos pela PTAX (DBC, SHV, SPY)
  offshore: ETFs de referência em dólar (SHV, IEF, LQD, 50% HYG + 50% EMB, SPY, EFA, EEM, VNQ, QAI, DBC, UUP)

O IPCA (BCB, série 433) vira um índice diário, distribuído igualmente pelos dias úteis de cada mês, para o
retorno real das classes locais.

Os cálculos (retorno, volatilidade, drawdown, janelas) são feitos no navegador sobre o período escolhido.
"""
import datetime as dt
import json
import re
import time
import urllib.parse
import urllib.request

URL = "https://api.comdinheiro.com.br/v1/ep1/import-data"

# classe -> lista de (código Comdinheiro, peso) e se converte de dólar para real pela PTAX
FONTES = {
    "br": [
        ("Caixa Pós", [("CDI", 1)], False, "CDI"),
        ("Pós Crédito", [("JGP_IDEXCDI", 1)], False, "Idex-CDI JGP"),
        ("Pré Fixado", [("ANBIMA_IRFM1%BE", 1)], False, "IRF-M 1+"),
        ("Inflação", [("ANBIMA_IMAB", 1)], False, "IMA-B"),
        ("Ações Brasil", [("IBOV", 1)], False, "Ibovespa"),
        ("FII", [("IFIX", 1)], False, "IFIX"),
        ("Multimercados & PE", [("ANBIMA_IHFA", 1)], False, "IHFA"),
        ("Commodities", [("US:DBC", 1)], True, "DBC em reais"),
        ("RF Internacional", [("US:SHV", 1)], True, "SHV em reais"),
        ("RV Internacional", [("US:SPY", 1)], True, "SPY em reais"),
    ],
    "gl": [
        ("Cash Equiv <12m", [("US:SHV", 1)], False, "SHV"),
        ("Government", [("US:IEF", 1)], False, "IEF"),
        ("Corporate", [("US:LQD", 1)], False, "LQD"),
        ("Global High Yield / EM", [("US:HYG", 0.5), ("US:EMB", 0.5)], False, "50% HYG + 50% EMB"),
        ("US Equities", [("US:SPY", 1)], False, "SPY"),
        ("Global Equities", [("US:EFA", 1)], False, "EFA"),
        ("EM  Equities", [("US:EEM", 1)], False, "EEM"),
        ("Reits", [("US:VNQ", 1)], False, "VNQ"),
        ("HF & PE", [("US:QAI", 1)], False, "QAI"),
        ("Commodities", [("US:DBC", 1)], False, "DBC"),
        ("Currencies", [("US:UUP", 1)], False, "UUP"),
    ],
}
# o que a planilha usava em cada classe (até o corte)
HIST = {
    "br": ["CDI CETIP", "Idex-CDI Geral JGP (antes de 07/2017, IRF-M 1)", "IRF-M 1+", "IMA-B", "Ibovespa",
           "IFIX (antes do início, IRF-M 1+)", "IHFA", "CRB Total Return em reais",
           "US Treasury Short Bond TR em reais", "S&P 500 em reais"],
    "gl": ["US Treasury Short Bond TR", "S&P US Treasury Bond Current 10-Year", "S&P 500 IG Corporate Bond",
           "S&P USD Global High Yield Corporate Bond (com EM)", "S&P 500 Total Return", "MSCI EAFE",
           "MSCI Emerging", "MSCI US REIT", "HFRX Global Hedge Fund", "CRB Total Return", "US Dollar Index (DXY)"],
}
BENCH = {"br": "CDI", "gl": "Treasury curto"}
PARAMS = [("data_fim", "dmenos1"), ("pagina", "1"), ("d", "MOEDA_ORIGINAL"), ("g", "1"), ("m", "0"),
          ("info_desejada", "numero_indice"), ("retorno", "discreto"), ("tipo_data", "du_br"),
          ("tipo_ajuste", "todosajustes"), ("num_casas", "2"), ("enviar_email", "0"), ("ordem_legenda", "1"),
          ("cabecalho_excel", "modo1"), ("classes_ativos", "hio94mrrlk3j"), ("ordem_data", "0"),
          ("rent_acum", "rent_acum"), ("minY", ""), ("maxY", ""), ("deltaY", ""), ("preco_nd_ant", "0"),
          ("base_num_indice", "100"), ("flag_num_indice", "0"), ("eixo_x", "Data"), ("startX", "0"),
          ("max_list_size", "20"), ("line_width", "2"), ("titulo_grafico", ""), ("legenda_eixoy", ""),
          ("tipo_grafico", "line"), ("script", ""), ("tooltip", "unica")]


def _num(s):
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s)
    s = str(s).strip()
    if not s or s.lower() in ("nd", "-"):
        return None
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def consultar(usuario, senha, codigos, ini, tentativas=3):
    """Número-índice diário dos códigos desde a data ini. Devolve (datas, {código: [valores]})."""
    url_interna = "HistoricoCotacao002.php?&x=" + "+".join(codigos) + "&data_ini=" + ini.strftime("%d%m%Y")
    for k, v in PARAMS:
        url_interna += "&%s=%s" % (k, v)
    corpo = urllib.parse.urlencode([("username", usuario), ("password", senha), ("URL", url_interna),
                                    ("format", "json3")]).encode()
    err = None
    for t in range(tentativas):
        try:
            req = urllib.request.Request(URL, data=corpo, method="POST",
                                         headers={"Content-Type": "application/x-www-form-urlencoded"})
            with urllib.request.urlopen(req, timeout=300) as r:
                j = json.loads(r.read().decode("utf-8", "replace"))
            if "tables" not in j:
                raise RuntimeError("API respondeu: %s" % (j.get("msg") or str(j)[:200]))
            break
        except Exception as e:
            err = e
            time.sleep(10 * (t + 1))
    else:
        raise RuntimeError("Comdinheiro: %s" % err)
    serie = None
    for k in sorted(j["tables"], key=lambda k: int(re.sub(r"\D", "", k) or 0)):
        tb = j["tables"][k]
        linhas = [tb[l] for l in sorted(tb, key=lambda l: int(re.sub(r"\D", "", l) or 0))]
        linhas = [[ln["col%d" % i] for i in range(len(ln))] for ln in linhas]
        if linhas and str(linhas[0][0]).strip().lower() == "data":
            serie = linhas
    if not serie:
        raise RuntimeError("resposta sem a tabela de cotações")
    cab = [c.strip().upper() for c in serie[0]]
    mapa = {c.replace("%BE", "+").upper(): c for c in codigos}
    datas, cols = [], {c: [] for c in codigos}
    for ln in serie[1:]:
        try:
            d = dt.datetime.strptime(ln[0].strip(), "%d/%m/%Y").date()
        except ValueError:
            continue
        datas.append(d)
        for i, c in enumerate(cab[1:], 1):
            if c in mapa:
                cols[mapa[c]].append(_num(ln[i]))
    return datas, cols


def retornos(v):
    """Retornos diários de um número-índice; buracos repetem o último valor (retorno zero)."""
    out, ult = [], None
    for x in v:
        if x is None or ult is None:
            out.append(0.0 if ult is not None else None)
        else:
            out.append(x / ult - 1)
        if x is not None:
            ult = x
    return out


def ipca_diario(datas, mensal):
    """Retorno diário do IPCA: a variação do mês distribuída geometricamente pelos dias úteis do mês.
    mensal: {(ano, mês): variação}. Mês sem IPCA divulgado usa o último conhecido."""
    por_mes = {}
    for d in datas:
        por_mes[(d.year, d.month)] = por_mes.get((d.year, d.month), 0) + 1
    ult = None
    taxa = {}
    for m in sorted(por_mes):
        if m in mensal:
            ult = mensal[m]
        taxa[m] = ult if ult is not None else 0.0
    return [(1 + taxa[(d.year, d.month)]) ** (1.0 / por_mes[(d.year, d.month)]) - 1 for d in datas]


def montar(mercado, base, cd_datas, cd_cols, ipca_mensal=None):
    """Junta a base da planilha (até o corte) com os retornos da Comdinheiro depois do corte."""
    b = base[mercado]
    datas = [dt.date.fromisoformat(x) for x in b["datas"]]
    corte = datas[-1]
    R = [list(x) for x in b["r"]]
    fontes = FONTES[mercado]
    ptax = retornos(cd_cols.get("PTAX", [])) if any(f[2] for f in fontes) else None
    rcod = {c: retornos(v) for c, v in cd_cols.items()}
    inicio_cd = {}
    for i, d in enumerate(cd_datas):
        if d <= corte:
            continue
        linha = []
        for nome, comp, fx, _ in fontes:
            r = 0.0
            for c, w in comp:
                x = rcod[c][i]
                if x is None:
                    r = None
                    break
                r += w * x
            if r is not None and fx:
                f = ptax[i] if ptax and ptax[i] is not None else 0.0
                r = (1 + r) * (1 + f) - 1
            linha.append(r)
        if any(x is None for x in linha):
            # alguma classe ainda sem cotação nesse dia: só aceita no fim da série (dados do dia incompletos)
            if i >= len(cd_datas) - 3:
                break
            linha = [0.0 if x is None else x for x in linha]
        datas.append(d)
        for k, x in enumerate(linha):
            R[k].append(x)
    out = {
        "moeda": "BRL" if mercado == "br" else "USD",
        "bench": BENCH[mercado],
        "corte": corte.isoformat(),
        "datas": [d.isoformat() for d in datas],
        "classes": [{"nome": f[0], "hist": HIST[mercado][k], "atual": f[3]} for k, f in enumerate(fontes)],
        # retornos diários em 1e-8 (inteiros, para o arquivo ficar pequeno)
        "r": [[int(round(x * 1e8)) for x in col] for col in R],
        "perfis": b["perfis"],
        "ret": [b["ret"].get(f[0], b["ret"].get(f[0].strip(), 0)) for f in fontes],
    }
    if mercado == "br" and ipca_mensal:
        out["ipca"] = [int(round(x * 1e8)) for x in ipca_diario(datas, ipca_mensal)]
    return out


def codigos(mercado):
    cs = []
    for _, comp, fx, _ in FONTES[mercado]:
        for c, _ in comp:
            if c not in cs:
                cs.append(c)
    if any(f[2] for f in FONTES[mercado]):
        cs.append("PTAX")
    return cs
