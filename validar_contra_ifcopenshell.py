#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Confronta a leitura de IFC feita pela página com a do kernel do IfcOpenShell.

Para que serve: a referência da página é a minha leitura do schema IFC. Ao
longo do desenvolvimento, ela errou índice de atributo, ignorou SameSense,
ignorou aparo de curva, desenhou calota onde o schema manda disco plano e
perdeu condutores inteiros por rasterização. Quase todos esses erros foram
achados por teste, por confronto com outra implementação ou durante o uso, e
não pela leitura do schema. Por isso, além dos testes de resposta conhecida,
essa leitura é confrontada com a de uma implementação independente e madura.

COMO RODAR (dois comandos):

    python -I validar_contra_ifcopenshell.py "modelo.ifc"
    python -I validar_contra_ifcopenshell.py "modelo.ifc" --comparar pagina.json

O pagina.json sai da página: aba Geometria -> botão "Baixar amostra de
validação". Salve-o na mesma pasta do arquivo IFC.

A amostra traz poucos elementos de propósito: a página lê o schema por
CONSTRUÇÃO, não por elemento, e o mesmo trecho de código lê toda extrusão do
arquivo. Três representantes grandes de cada construção cobrem os mesmos
caminhos de código que o modelo inteiro cobriria. Por isso a linha
"só no kernel" vem alta -- é o resultado esperado da amostragem, não falha.

COMO LER O RESULTADO:

  - Hausdorff P95 abaixo do piso  -> as duas leituras concordam ali.
  - acima do piso                 -> uma das duas está errada, e o elemento
                                     merece inspeção manual contra o schema.
                                     NÃO assuma que o kernel é o certo.
  - elemento só de um lado        -> cobertura diferente (ou amostragem),
                                     não divergência de geometria.

O PISO: as duas nuvens amostram a mesma superfície com densidades diferentes, e
Hausdorff entre amostras tem piso igual à distância típica entre pontos
vizinhos, não zero. O script estima esse piso por elemento. Concluir
"divergência" abaixo dele é ler ruído de amostragem como geometria.

Usa P95 e não o máximo: o máximo é sempre dominado por um único vértice de
canto ou de polo da tesselação e não descreve a superfície.
"""
import argparse
import json
import math
import os
import sys


# ---------------------------------------------------------------- vizinhança

_BACKEND = None


def backend():
    """scipy > numpy > python puro. Só muda a velocidade, não o resultado."""
    global _BACKEND
    if _BACKEND is None:
        try:
            from scipy.spatial import cKDTree  # noqa: F401
            _BACKEND = "scipy"
        except Exception:
            try:
                import numpy  # noqa: F401
                _BACKEND = "numpy"
            except Exception:
                _BACKEND = "puro"
    return _BACKEND


def _nn_scipy(a, b, excluir):
    import numpy as np
    from scipy.spatial import cKDTree
    arv = cKDTree(np.asarray(b, dtype=float))
    k = min(2 if excluir else 1, len(b))
    d, _ = arv.query(np.asarray(a, dtype=float), k=k)
    if d.ndim == 1:
        return d.tolist()
    if not excluir or d.shape[1] == 1:
        return d[:, 0].tolist()
    # a primeira coluna é o próprio ponto quando a nuvem é a mesma
    return np.where(d[:, 0] <= 1e-9, d[:, 1], d[:, 0]).tolist()


def _nn_numpy(a, b, excluir):
    import numpy as np
    A = np.asarray(a, dtype=float)
    B = np.asarray(b, dtype=float)
    saida = np.empty(len(A))
    bloco = max(1, int(4e6 // max(len(B), 1)))
    for i in range(0, len(A), bloco):
        p = A[i:i + bloco]
        d2 = ((p[:, None, :] - B[None, :, :]) ** 2).sum(-1)
        if excluir:
            d2[d2 <= 1e-18] = np.inf
        saida[i:i + bloco] = np.sqrt(d2.min(axis=1))
    return saida.tolist()


def _nn_puro(a, b, excluir):
    xs = [q[0] for q in b]
    ys = [q[1] for q in b]
    zs = [q[2] for q in b]
    ext = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs), 1e-9)
    lado = max(ext / max(int(round(len(b) ** (1 / 3))), 1), 1e-9)
    grade = {}
    for q in b:
        grade.setdefault((int(q[0] // lado), int(q[1] // lado), int(q[2] // lado)), []).append(q)

    saida = []
    for q in a:
        cx, cy, cz = int(q[0] // lado), int(q[1] // lado), int(q[2] // lado)
        melhor, anel = float("inf"), 1
        while True:
            for dx in range(-anel, anel + 1):
                for dy in range(-anel, anel + 1):
                    for dz in range(-anel, anel + 1):
                        for r in grade.get((cx + dx, cy + dy, cz + dz), ()):
                            d = (q[0] - r[0]) ** 2 + (q[1] - r[1]) ** 2 + (q[2] - r[2]) ** 2
                            if excluir and d <= 1e-18:
                                continue
                            if d < melhor:
                                melhor = d
            # só para quando o anel já cobre a melhor distância achada: parar
            # antes pode devolver um vizinho que não é o mais próximo
            if melhor < float("inf") and (anel * lado) ** 2 >= melhor:
                break
            anel += 1
            if anel > 40:
                break
        saida.append(math.sqrt(melhor) if melhor < float("inf") else float("inf"))
    return saida


def vizinho_mais_proximo(a, b, excluir_coincidente=False):
    """Para cada ponto de `a`, a distância ao ponto mais próximo de `b`.
    Com excluir_coincidente, ignora candidatos à distância zero -- é o que
    permite medir o espaçamento de uma nuvem contra ela mesma."""
    if not a or not b:
        return []
    bk = backend()
    try:
        if bk == "scipy":
            return _nn_scipy(a, b, excluir_coincidente)
        if bk == "numpy":
            return _nn_numpy(a, b, excluir_coincidente)
    except Exception:
        pass
    return _nn_puro(a, b, excluir_coincidente)


# -------------------------------------------------------------------- pisos

def espacamento(pts, amostra=300):
    """Distância típica entre vizinhos DENTRO de uma nuvem (mediana da
    distância de cada ponto ao vizinho mais próximo, ele mesmo excluído).

    A versão anterior deste script comparava a primeira fatia da nuvem contra
    o resto dela, o que mede a distância entre duas regiões da peça e não o
    espaçamento local: dava piso invertido (grosseiro < fino) e escondia um
    deslocamento real de 5 mm."""
    if len(pts) < 2:
        return 0.0
    passo = max(1, len(pts) // amostra)
    sub = pts[::passo][:amostra]
    d = [x for x in vizinho_mais_proximo(sub, pts, excluir_coincidente=True)
         if 0 < x < float("inf")]
    if not d:
        return 0.0
    d.sort()
    return d[len(d) // 2]


def piso_de_amostragem(a, b):
    """Fator 1.0 calibrado em deslocamentos sintéticos conhecidos: abaixo disso
    o método passa a acusar divergência onde só há diferença de densidade."""
    return 1.0 * max(espacamento(a), espacamento(b))


# ------------------------------------------------------------------- kernel

def _eixos_da_matriz(forma):
    """Devolve (ex, ey, ez, origem) da colocação do elemento, ou None.

    O formato muda entre versões do IfcOpenShell: lista de 12 (coluna-maior),
    lista de 16 (coluna-maior ou linha-maior) ou numpy 4x4. Discrimina pelo
    lugar onde está a translação."""
    try:
        m = forma.transformation.matrix
    except Exception:
        return None

    # Cuidado: um array numpy TEM atributo .data (o buffer de memória), então
    # um getattr(m, "data", m) direto devolve um memoryview e perde a matriz.
    candidatos = [m]
    bruto = getattr(m, "data", None)
    if bruto is not None and not isinstance(bruto, (memoryview, bytes, bytearray)):
        candidatos.append(bruto)

    for dados in candidatos:
        try:
            if tuple(getattr(dados, "shape", ())) == (4, 4):
                return ([float(dados[i][0]) for i in range(3)],
                        [float(dados[i][1]) for i in range(3)],
                        [float(dados[i][2]) for i in range(3)],
                        [float(dados[i][3]) for i in range(3)])
            v = [float(x) for x in list(dados)]
        except Exception:
            continue
        if len(v) == 12:
            return v[0:3], v[3:6], v[6:9], v[9:12]
        if len(v) == 16:
            if abs(v[3]) < 1e-9 and abs(v[7]) < 1e-9 and abs(v[11]) < 1e-9:
                return v[0:3], v[4:7], v[8:11], v[12:15]       # coluna-maior
            return ([v[0], v[4], v[8]], [v[1], v[5], v[9]],
                    [v[2], v[6], v[10]], [v[3], v[7], v[11]])  # linha-maior
    return None


def _identidade(base):
    alvo = ((1, 0, 0), (0, 1, 0), (0, 0, 1), (0, 0, 0))
    for vet, ref in zip(base, alvo):
        for x, y in zip(vet, ref):
            if abs(x - y) > 1e-7:
                return False
    return True


def carregar_kernel(caminho_ifc, deflexao, max_pontos, guids=None, verboso=True):
    try:
        import ifcopenshell
        import ifcopenshell.geom
    except ImportError:
        sys.exit("IfcOpenShell não encontrado neste interpretador.\n"
                 "Rode com o mesmo python em que 'import ifcopenshell' funciona.")

    versao = getattr(ifcopenshell, "version", "?")
    modelo = ifcopenshell.open(caminho_ifc)
    ajustes = ifcopenshell.geom.settings()

    # Coordenadas no sistema do projeto. O nome do ajuste mudou entre versões;
    # na 0.8+ o atributo USE_WORLD_COORDS não existe mais e a chamada antiga
    # falhava em silêncio, devolvendo tudo em coordenada local.
    via = None
    for nome in ("use-world-coords", "USE_WORLD_COORDS", "use_world_coords"):
        try:
            alvo = getattr(ajustes, nome) if nome.isupper() or "_" in nome else nome
            ajustes.set(alvo, True)
            via = nome
            break
        except Exception:
            continue
    for nome in ("mesher-linear-deflection", "deflection-tolerance"):
        try:
            ajustes.set(nome, deflexao)
            break
        except Exception:
            continue

    if verboso:
        print(f"  IfcOpenShell {versao} | vizinhança: {backend()} | "
              f"coord. mundo: {via or 'NENHUM AJUSTE ACEITO'}", file=sys.stderr)

    alvo_guids = set(guids) if guids else None
    saida, falhas, sem_repr, reposicionados = {}, [], 0, 0
    produtos = modelo.by_type("IfcProduct")
    for i, p in enumerate(produtos):
        if alvo_guids is not None and p.GlobalId not in alvo_guids:
            continue
        if not getattr(p, "Representation", None):
            sem_repr += 1
            continue
        try:
            forma = ifcopenshell.geom.create_shape(ajustes, p)
        except Exception as erro:
            falhas.append((p.GlobalId, str(erro)[:80]))
            continue
        v = forma.geometry.verts
        if not v:
            continue
        bruto = [(v[k], v[k + 1], v[k + 2]) for k in range(0, len(v), 3)]

        # Rede de segurança, independente de versão: se a matriz de colocação
        # NÃO é identidade, os vértices ainda estão em coordenada local e
        # precisam ser levados ao sistema do projeto. Se é identidade (ajuste
        # de mundo pegou, ou o elemento está na origem), aplicar não muda nada.
        base = _eixos_da_matriz(forma)
        if base is not None and not _identidade(base):
            ex, ey, ez, o = base
            bruto = [(o[0] + x * ex[0] + y * ey[0] + z * ez[0],
                      o[1] + x * ex[1] + y * ey[1] + z * ez[1],
                      o[2] + x * ex[2] + y * ey[2] + z * ez[2])
                     for (x, y, z) in bruto]
            reposicionados += 1

        pts = [[round(x, 5), round(y, 5), round(z, 5)] for (x, y, z) in bruto]
        if max_pontos and len(pts) > max_pontos:
            passo = len(pts) / max_pontos
            pts = [pts[int(j * passo)] for j in range(max_pontos)]
        saida[p.GlobalId] = pts
        if verboso and (i + 1) % 500 == 0:
            print(f"  ... {i + 1}/{len(produtos)}", file=sys.stderr)

    if verboso and reposicionados:
        print(f"  {reposicionados} elemento(s) levados da coordenada local para a "
              f"do projeto pela matriz de colocação", file=sys.stderr)
    return saida, falhas, sem_repr


# ---------------------------------------------------------------- comparação

def caixa(nuvens):
    lo = [float("inf")] * 3
    hi = [float("-inf")] * 3
    for pts in nuvens:
        for q in pts:
            for e in range(3):
                if q[e] < lo[e]:
                    lo[e] = q[e]
                if q[e] > hi[e]:
                    hi[e] = q[e]
    return None if lo[0] == float("inf") else (lo, hi)


def checar_coordenadas(pagina, kernel):
    """Alerta de sistema de coordenadas trocado.

    Mede SÓ nos elementos presentes nos dois lados. Medir a caixa das nuvens
    inteiras dá alarme falso sempre que um dos lados é amostra: a amostra ocupa
    um canto do modelo, os centros ficam metros afastados, e o aviso dispara
    sem que haja nada errado."""
    comuns = [g for g in pagina if g in kernel]
    if not comuns:
        return None, False
    cp = caixa([pagina[g] for g in comuns])
    ck = caixa([kernel[g] for g in comuns])
    if not cp or not ck:
        return None, False
    dc = max(abs((ck[0][e] + ck[1][e]) / 2 - (cp[0][e] + cp[1][e]) / 2) for e in range(3))
    tam = max(max(ck[1][e] - ck[0][e], cp[1][e] - cp[0][e]) for e in range(3)) or 1.0
    texto = (f"Nos {len(comuns)} elemento(s) em comum -- extensão página "
             f"{['%.2f' % (cp[1][e] - cp[0][e]) for e in range(3)]} m | kernel "
             f"{['%.2f' % (ck[1][e] - ck[0][e]) for e in range(3)]} m | "
             f"centros afastados {dc:.3f} m")
    return texto, dc > 0.25 * tam


def comparar(pagina, kernel, limite):
    linhas = []
    for g in sorted(set(pagina) | set(kernel)):
        a, b = pagina.get(g), kernel.get(g)
        if not a:
            linhas.append((g, None, None, None, "so_no_kernel"))
            continue
        if not b:
            linhas.append((g, None, None, None, "so_na_pagina"))
            continue
        todas = sorted(x for x in (vizinho_mais_proximo(a, b) +
                                   vizinho_mais_proximo(b, a)) if x < float("inf"))
        if not todas:
            linhas.append((g, None, None, None, "sem_medida"))
            continue
        h95 = todas[int(0.95 * (len(todas) - 1))]
        hmax = todas[-1]
        piso = piso_de_amostragem(a, b)
        classe = "concordam" if h95 <= max(piso, limite) else "DIVERGEM"
        linhas.append((g, h95, hmax, piso, classe))
    return linhas


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ifc")
    ap.add_argument("saida_json", nargs="?", default=None,
                    help="onde gravar a nuvem do kernel (padrão: <ifc>_kernel.json)")
    ap.add_argument("--comparar", metavar="PAGINA_JSON",
                    help="JSON exportado pela página; compara e dá o veredito por elemento")
    ap.add_argument("--deflexao", type=float, default=0.001,
                    help="tolerância de tesselação do kernel, em metros (padrão 0.001)")
    ap.add_argument("--max-pontos", type=int, default=3000,
                    help="teto de pontos por elemento (padrão 3000; 0 = sem teto)")
    ap.add_argument("--limite", type=float, default=0.001,
                    help="limite absoluto de concordância, em metros (padrão 0.001)")
    ap.add_argument("--guids", metavar="G", nargs="+",
                    help="restringe a estes GlobalId (útil para um elemento só)")
    args = ap.parse_args()

    saida_json = args.saida_json or (os.path.splitext(args.ifc)[0] + "_kernel.json")

    print("Lendo com o kernel do IfcOpenShell...", file=sys.stderr)
    kernel, falhas, sem_repr = carregar_kernel(
        args.ifc, args.deflexao, args.max_pontos, args.guids)
    with open(saida_json, "w", encoding="utf-8") as f:
        json.dump(kernel, f)
    print(f"  {len(kernel)} elemento(s) com geometria -> {saida_json}")
    print(f"  {sem_repr} sem representação, {len(falhas)} falha(s) do kernel")
    for g, e in falhas[:5]:
        print(f"    falhou {g}: {e}")

    if not args.comparar:
        print("\nAgora exporte na página (aba Geometria, botão")
        print('"Baixar amostra de validação"), salve o pagina.json junto do IFC e rode:')
        print(f'  python -I "{os.path.basename(sys.argv[0])}" "{args.ifc}" --comparar pagina.json')
        return 0

    with open(args.comparar, encoding="utf-8") as f:
        pagina = json.load(f)

    texto, suspeito = checar_coordenadas(pagina, kernel)
    if texto:
        print("\n" + texto)
    if suspeito:
        print("\n*** ATENÇÃO: nos elementos em comum, as duas nuvens não ocupam a ***")
        print("*** mesma região do espaço. Isso é diferença de sistema de         ***")
        print("*** coordenadas, não de geometria: o veredito abaixo não vale.     ***")

    print(f"\nComparando {len(pagina)} elemento(s) da página contra {len(kernel)} do kernel...",
          file=sys.stderr)
    linhas = comparar(pagina, kernel, args.limite)

    cont = {}
    for l in linhas:
        cont[l[4]] = cont.get(l[4], 0) + 1
    print("\n--- VEREDITO ---")
    for c, n in sorted(cont.items(), key=lambda x: -x[1]):
        print(f"  {c:<16} {n}")

    conf = [l for l in linhas if l[4] == "concordam"]
    if conf:
        piores = sorted(conf, key=lambda l: -(l[1] / l[3] if l[3] else 0))[:3]
        print("\n  concordância mais apertada (P95 / piso):")
        for g, h95, _, piso, _ in piores:
            raz = (h95 / piso) if piso else float("inf")
            print(f"    {h95*1000:8.2f} mm / {piso*1000:8.2f} mm = {raz:5.2f}  {g}")

    div = [l for l in linhas if l[4] == "DIVERGEM"]
    div.sort(key=lambda l: -(l[1] or 0))
    if div:
        print(f"\n--- {len(div)} ELEMENTO(S) EM QUE AS DUAS LEITURAS DISCORDAM ---")
        print("   P95 (mm) | máx (mm) |  piso (mm) | GlobalId")
        for g, h95, hmax, piso, _ in div[:40]:
            print(f"  {h95*1000:9.2f} | {hmax*1000:8.2f} | {piso*1000:10.2f} | {g}")
        print("\nCada linha é um elemento em que uma das duas implementações está errada.")
        print("Abra o elemento no arquivo e confira contra o schema: não assuma que o")
        print("kernel está certo nem que a página está.")
    else:
        print("\nNenhuma divergência acima do piso de amostragem. Isso NÃO prova que a")
        print("leitura da página está correta -- prova que ela concorda com o IfcOpenShell")
        print("nos elementos que os dois avaliam, que é a evidência mais forte disponível")
        print("sem conferir o schema à mão, elemento por elemento.")

    so_pagina = cont.get("so_na_pagina", 0)
    so_kernel = cont.get("so_no_kernel", 0)
    if so_pagina or so_kernel:
        print(f"\nCobertura: {so_pagina} só na página, {so_kernel} só no kernel.")
        print("Com a amostra de validação, 'só no kernel' alto é o esperado -- a amostra")
        print("traz poucos elementos de propósito. Só na página seria o caso a investigar.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
