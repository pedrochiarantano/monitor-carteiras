# Hub · Etti Partners

Quatro seções no menu lateral: **Simulação** (planejamento patrimonial: projeção de longevidade do patrimônio em termos reais, com estudos salvos cifrados em `data/simulacoes.enc`), **Monitor de Carteiras** (posições da Comdinheiro), **Monitor de Fundos** (fundos, FIIs e listados, com dados públicos da CVM, ANBIMA, B3, Banco Central e Yahoo Finance) e **Monitor de Performance** (carteiras recomendadas por perfil de risco: resultado e composição CDI/Estratégico/Tático/Selection, índices, retorno x volatilidade, volatilidade móvel de 6 e 12 meses, drawdown e retornos mensais, a partir do Histórico de Cotação da Comdinheiro; `tools/performance.py` e `tools/atualizar_performance.py`). Há uma chave Onshore/Offshore no topo: no offshore o benchmark é o T-Bill (BIL), os índices são ETFs de referência e Tático e Selection são uma coisa só (carteira − estratégica); nos trechos em que a carteira recomendada offshore não tem cota própria na Comdinheiro, usa-se a variação da carteira estratégica (`--off`, grava `performance_off.enc`; segredos opcionais `COMDINHEIRO_OFF_USER`/`COMDINHEIRO_OFF_PASS`). As carteiras recomendadas são portfólios do login dono delas na Comdinheiro: esse login vai nos segredos `COMDINHEIRO_PERF_USER` e `COMDINHEIRO_PERF_PASS`.

Site estático (GitHub Pages) com login por usuário e senha. **Os dados de clientes ficam criptografados** em `data/*.enc` (AES-256-GCM): sem um usuário e senha válidos, os arquivos são ilegíveis, mesmo com o repositório público.

## Como funciona

- `data/usuarios.json`: para cada usuário, a chave de dados cifrada com uma chave derivada da senha (PBKDF2-SHA256, 310 mil iterações). As senhas não ficam guardadas em lugar nenhum.
- `data/posicoes.enc`, `meta.enc`, `historico.enc`: posições da Comdinheiro, atualizadas todo dia útil às 07:17 pelo GitHub Actions.
- `data/duracoes.enc`: duration estimada dos fundos (carteira aberta na CVM + taxas ANBIMA), recalculada todo dia 16. Estimativas anteriores são mantidas quando um ativo não é recalculado.
- `data/fundos_cadastro.enc`: cadastro do Monitor de Fundos (ativos, classes, segmentos e benchmarks), editável na aba **Cadastro**.
- Ramo `base-fundos` (regravado a cada atualização, sem histórico, para o repositório não crescer): `fundos_base.enc` (cotas, índices, captação e proventos dos últimos ~5 anos), `fundos.enc` (métricas, ranking e status das fontes) e `fundos_series.enc` (séries semanais para os gráficos) `performance.enc` e `performance_off.enc` (Monitor de Performance onshore e offshore) e `aa.enc` (Asset Allocation). Atualizado todo dia útil junto com as posições; quando alguém cadastra um ativo, o histórico dele é baixado na hora (`tools/atualizar_fundos.py --modo novos`).
- `data/cotas_carteiras.enc`: lista das cotas das carteiras dos clientes na Comdinheiro (Ext_<carteira>_Cota) e datas de início da gestão; `tools/atualizar_cotas.py` gera `cotas.enc` (rentabilidade mensal desde o início contra CDI e CDI+, mostrada na aba Carteiras) até o último fechamento mensal.
- `data/config.enc`: IPS, carteira modelo, classificações, durations manuais e alertas reconhecidos. **Os jobs automáticos nunca alteram este arquivo**; só a página, quando alguém edita.

## Secrets do repositório (Settings → Secrets and variables → Actions)

| Nome | Conteúdo |
|---|---|
| `COMDINHEIRO_USER` | usuário da API Comdinheiro |
| `COMDINHEIRO_PASS` | senha da API Comdinheiro |
| `DATA_KEY` | chave de dados (32 bytes em base64) |

## Rodar manualmente

Actions → *Atualizar e publicar* → *Run workflow* → escolha `diario` (posições, fundos e performance), `posicoes`, `fundos`, `performance`, `duracoes`, `tudo` ou `so-publicar`.

## Editar pela página

Edições de IPS, modelo, classificação, durations manuais e o cadastro de fundos são gravadas no repositório pela própria página. Cada pessoa que edita precisa configurar, em **Acesso**, um token do GitHub (fine-grained, só este repositório, *Contents: Read and write*). Sem token, as alterações ficam só no navegador.

## Usuários

Administradores criam e removem usuários em **Acesso**. Remover um usuário tira o acesso pela página; para invalidar de vez o que ele já poderia ter decifrado, é preciso trocar a `DATA_KEY` e recifrar os arquivos.

## Produtos (carteira recomendada)

`tools/atualizar_produtos.py` monta `produtos.enc` (cifrado) com os produtos de cada classe das carteiras modelo da Comdinheiro
(onshore `ModeloOnCons/Mode/Arro` e offshore `ModeloOffCons/Mode/Arro`, sempre o maior número com cota recente).

- **Composição**: `explode(carteira)` no Histórico de Cotação; os pesos saem de mínimos quadrados não negativos sobre os
  últimos 90 dias úteis (ajuste exato, R² = 1). Usa a conta `COMDINHEIRO_PERF_*`, a mesma das Performances.
- **Limite da Comdinheiro**: essa conta tem 600 páginas por mês no Histórico de Cotação. Por isso a rotina diária só
  atualiza os Produtos uma vez por semana. Sem cota, a composição vem da última leitura (`data/produtos_pesos.enc`, cifrado)
  e os históricos dos produtos, os benchmarks e o cadastro dos fundos vêm da conta principal (`COMDINHEIRO_*`).
- **Informações de cada produto**: classe, status, liquidez e observações em `data/produtos_info.enc` (cifrado), extraído das
  planilhas *Análises_Produtos* e *Carteira Recomendada Offshore*; cadastro dos fundos (aplicação mínima, taxas, benchmark,
  resgate, PL) pelo ComparaFundos, com cache de 7 dias.
- Rodar só esta parte: Actions → *Atualizar e publicar* → tarefa `produtos` (`produtos-diag` lista os pesos no log).

## Simulação · Asset Allocation

Simula uma alocação estática por classe de ativos, local (R$) ou offshore (US$), com as bandas por perfil e
as premissas de retorno das planilhas AssetAllocationBR/GL. Base histórica: as séries diárias das planilhas
(Quantum Axis) de 2008 a 30/11/2023, cifradas em `data/aa_base.enc`; depois disso, Comdinheiro (mesmos índices
locais; ETFs de referência em dólar, convertidos pela PTAX nas classes internacionais da carteira local) e
IPCA do Banco Central. `tools/asset_allocation.py` e `tools/atualizar_aa.py` geram `aa.enc`; o período, as
janelas móveis e todos os indicadores são calculados no navegador.
