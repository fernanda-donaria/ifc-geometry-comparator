# ifc-geometry-comparator

Ferramenta de análise de divergências geométricas entre a geometria descrita em
um arquivo IFC e a exibida por visualizadores IFC.
Versão **1.0.13** · arquivo único HTML · sem dependências · roda no navegador.

---

## O que faz

Lê o arquivo IFC, gera uma geometria de referência derivada da especificação do
esquema e a compara com as silhuetas extraídas de capturas ortográficas de cada
visualizador. A medida principal é o percentil 95 (P95) da distância de
contorno, atribuída a cada elemento pelo GUID. Gera um relatório com:

- Mapas de diferença (Referência × A, Referência × B, A × B)
- P95 e média das distâncias em milímetros
- Piso da medição (limite de resolução) e classificação por elemento
- Detecção de elementos ausentes da captura
- Tabela de elementos em CSV
- Relatório standalone em HTML

## Como usar

1. Abra `analisador_ifc.html` em qualquer navegador (Chrome, Firefox, Edge).
2. Na aba **Diagnóstico**, carregue o arquivo `.ifc`.
3. Na aba **Referência 2D**, confira a silhueta de referência gerada a partir do arquivo.
4. Na aba **Comparar**, carregue as capturas de cada visualizador e execute a comparação.
5. Use **Gerar relatório** e copie o relatório (HTML) ou a tabela de elementos (CSV).

A aba **Como usar** detalha o protocolo de captura, e a aba **Limites** descreve
o que a ferramenta não mede.

## Parâmetros principais

| Parâmetro | Valor padrão | Descrição |
|---|---|---|
| Tolerância de extração | automática: 0,25 × limiar de Otsu, limitada a 6–60 | Distância de cor ao fundo acima da qual o pixel pertence ao modelo |
| Piso da medição | `max(resíduo do alinhamento, 1 px)` | Limite inferior da medição |
| Observável | exclusividade ≥ 5% | Mínimo de pixels exclusivos para medir o elemento |
| Medida confiável | exclusividade ≥ 50% | Elemento pouco contaminado por sobreposição |
| Tolerâncias de robustez | 0,6 / 1,0 / 1,7 × automática | Banda do teste de robustez |
| Classificação | consistente: P95 ≤ 1 × piso · leve: 1–3 × piso · significativa: > 3 × piso | Limites expressos em múltiplos do piso |
| Ausente | pegada < 10% e P95 > 50% da diagonal | Elemento não desenhado na captura |
| Guarda de alinhamento | resíduo > 15% do menor lado do quadro | Resultado recusado |

## Requisitos

- Navegador com suporte a Canvas API e ES2020 (qualquer versão atual)
- Capturas PNG ou JPEG em projeção ortográfica, com fundo claro e elementos em cor uniforme
- Escala conhecida (mm/px) ou captura de calibração

## Validação contra a IfcOpenShell

O script `validar_contra_ifcopenshell.py` confronta a geometria de referência
da página com a gerada pelo kernel da IfcOpenShell (seção 3.4 do TCC).
Requer Python com `ifcopenshell`; `scipy` ou `numpy` são opcionais e só
aceleram o cálculo.

1. Na página, aba **Geometria**, clique em **Baixar amostra de validação** e
   salve o `pagina.json` na mesma pasta do arquivo IFC.
2. Rode:

       python -I validar_contra_ifcopenshell.py modelo.ifc --comparar pagina.json

Um elemento é considerado concordante quando o P95 da distância entre as duas
nuvens fica abaixo do piso de amostragem (espaçamento da nuvem mais esparsa)
ou de 1 mm (`--limite`), o que for maior.

Na comparação individual dos 92 eletrodutos (Tabela 3 do TCC), o script foi
executado um elemento por vez com `--guids`. A execução foi interrompida
manualmente nos elementos cuja geometria a IfcOpenShell não concluiu em 20 s,
registrados como "não concluiu".

O script grava a nuvem do kernel em `<modelo>_kernel.json`. Esse arquivo e o
`pagina.json` contêm a geometria do projeto analisado e não devem ser
publicados.

## Histórico de versões

| Versão | Natureza da mudança |
|---|---|
| 1.0.1 | Versão inicial |
| 1.0.2 | Correções de estabilidade |
| 1.0.3–1.0.6 | Interface e tema |
| 1.0.7 | Escopo limitado a elemento único (resultado) |
| 1.0.8 | Guarda de alinhamento: recusa resultado se resíduo > 15% do quadro (resultado) |
| 1.0.9 | Correção de registro herdado ao trocar vista/resolução (resultado) |
| 1.0.10 | Coluna A×B no relatório |
| 1.0.11 | Arbitragem e linha CSV no relatório |
| 1.0.12 | Três mapas de diferença no relatório |
| 1.0.13 | Detecção de elementos ausentes da captura (resultado) |

Versões marcadas como **(resultado)** alteram valores medidos ou classificados,
não apenas a apresentação.

## Contexto

Desenvolvida como artefato de pesquisa para o Trabalho de Conclusão de Curso
em Engenharia Civil (UFAL, 2026), no âmbito de um estudo sobre divergências
geométricas em modelos IFC entre visualizadores.

## Licença

MIT
