"""QR code minimal : version 3, correction L, 53 caractères au plus. Suffit pour une adresse locale."""

TAILLE, DONNEES, CORRECTION = 29, 55, 15


def _correction(donnees):
    exp, log, x = [0] * 512, [0] * 256, 1
    for i in range(255):
        exp[i], log[x] = x, i
        x = x << 1 ^ (0x11D if x & 128 else 0)
    for i in range(255, 512):
        exp[i] = exp[i - 255]
    generateur = [1]
    for i in range(CORRECTION):
        suivant = generateur + [0]
        for j, g in enumerate(generateur):
            suivant[j + 1] ^= exp[log[g] + i] if g else 0
        generateur = suivant
    reste = list(donnees) + [0] * CORRECTION
    for i in range(len(donnees)):
        tete = reste[i]
        if tete:
            for j, g in enumerate(generateur):
                reste[i + j] ^= exp[log[g] + log[tete]]
    return reste[-CORRECTION:]


def matrice(texte):
    octets = texte.encode()
    if len(octets) > DONNEES - 2:
        raise ValueError("Adresse trop longue pour le QR code.")
    bits = f"0100{len(octets):08b}" + "".join(f"{o:08b}" for o in octets) + "0000"
    codes = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    codes += [(0xEC, 0x11)[i % 2] for i in range(DONNEES - len(codes))]
    bits = "".join(f"{c:08b}" for c in codes + _correction(codes)) + "0" * 7

    n = TAILLE
    m = [[None] * n for _ in range(n)]
    for a, b in ((0, 0), (0, n - 7), (n - 7, 0)):  # repères des coins
        for i in range(-1, 8):
            for j in range(-1, 8):
                if 0 <= a + i < n and 0 <= b + j < n:
                    m[a + i][b + j] = int(0 <= i < 7 and 0 <= j < 7 and max(abs(i - 3), abs(j - 3)) != 2)
    for i in range(-2, 3):
        for j in range(-2, 3):
            m[22 + i][22 + j] = int(max(abs(i), abs(j)) != 1)
    for i in range(8, n - 8):
        m[6][i] = m[i][6] = 1 - i % 2

    # Format : correction L, masque 0.
    f = 0b01000 << 10
    for i in range(14, 9, -1):
        if f >> i & 1:
            f ^= 0b10100110111 << i - 10
    f = (0b01000 << 10 | f) ^ 0b101010000010010
    for i in range(15):
        b = f >> i & 1
        m[i if i < 6 else i + 1 if i < 8 else n - 15 + i][8] = b
        m[8][n - 1 - i if i < 8 else 7 if i == 8 else 14 - i] = b
    m[n - 8][8] = 1

    i, colonne, monte = 0, n - 1, True
    while colonne > 0:
        if colonne == 6:
            colonne -= 1
        for ligne in (range(n - 1, -1, -1) if monte else range(n)):
            for c in (colonne, colonne - 1):
                if m[ligne][c] is None:
                    m[ligne][c] = int(bits[i]) ^ ((ligne + c) % 2 == 0)
                    i += 1
        colonne, monte = colonne - 2, not monte
    return m


def trace(texte):
    """Tracé SVG (attribut `d`), dans un carré de TAILLE + 8 modules, marge comprise."""
    return "".join(f"M{j + 4} {i + 4}h1v1h-1z" for i, ligne in enumerate(matrice(texte))
                   for j, v in enumerate(ligne) if v)
