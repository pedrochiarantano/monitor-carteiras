# -*- coding: utf-8 -*-
"""Atualiza as séries do Asset Allocation (Simulação), local e offshore.

Lê a base da planilha (data/aa_base.enc), busca na Comdinheiro os retornos depois do corte da planilha
e o IPCA no Banco Central, e grava <pasta>/aa.enc (cifrado).

Uso: python tools/atualizar_aa.py data _base [--se-necessario]
Variáveis de ambiente: COMDINHEIRO_USER e COMDINHEIRO_PASS (ou COMDINHEIRO_PERF_*), DATA_KEY.
  --se-necessario  não consulta se o arquivo já vai até o dia útil anterior.
"""
import os, sys, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cripto
import asset_allocation as A
from atualizar_monitor import dia_util_anterior
from fundos import sgs, hoje_br


def main():
    sys.stdout.reconfigure(line_buffering=True)
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dados = args[0] if args else "data"
    pasta = args[1] if len(args) > 1 else "_base"
    os.makedirs(pasta, exist_ok=True)
    key = cripto.chave()
    arq = os.path.join(pasta, "aa.enc")
    alvo = dia_util_anterior(hoje_br().date())
    if "--se-necessario" in sys.argv:
        ant = cripto.ler(arq, key, None)
        if ant and min(ant[m]["datas"][-1] for m in ("br", "gl")) >= alvo.isoformat():
            print("Asset Allocation já vai até %s; nada a fazer." % alvo.strftime("%d/%m/%Y"))
            return
    base = cripto.ler(os.path.join(dados, "aa_base.enc"), key)
    usuario = os.environ.get("COMDINHEIRO_USER") or os.environ["COMDINHEIRO_PERF_USER"]
    senha = os.environ.get("COMDINHEIRO_PASS") or os.environ["COMDINHEIRO_PERF_PASS"]

    # IPCA mensal (BCB, série 433), para o retorno real das classes locais
    ds, vs = sgs(433, dt.date(2007, 12, 1))
    ipca = {(d.year, d.month): v / 100 for d, v in zip(ds, vs)}
    if not ipca:
        print("Aviso: IPCA do Banco Central indisponível; retorno real fica sem desconto da inflação.")

    out = {"gerado_em": hoje_br().strftime("%Y-%m-%dT%H:%M"), "fonte": "Planilhas AssetAllocationBR/GL (Quantum) + Comdinheiro"}
    for m in ("br", "gl"):
        corte = dt.date.fromisoformat(base[m]["datas"][-1])
        datas, cols = A.consultar(usuario, senha, A.codigos(m), corte - dt.timedelta(days=7))
        vazios = [c for c, v in cols.items() if not any(x is not None for x in v)]
        if vazios:
            raise SystemExit("Comdinheiro sem dados para: " + ", ".join(vazios))
        out[m] = A.montar(m, base, datas, cols, ipca if m == "br" else None)
        print("Asset Allocation %s: %d dias, de %s a %s (planilha até %s)" % (
            m, len(out[m]["datas"]), out[m]["datas"][0], out[m]["datas"][-1], out[m]["corte"]))
    out["ref"] = min(out["br"]["datas"][-1], out["gl"]["datas"][-1])
    cripto.gravar(arq, out, key)
    print("Gravado %s (até %s)" % (arq, out["ref"]))


if __name__ == "__main__":
    main()
