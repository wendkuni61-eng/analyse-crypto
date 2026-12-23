"""Noms des cryptos, et tri entre vraies cryptos et autres jetons (actions, stablecoins).

NOMS : cryptos établies, les seules où l'application cherche des opportunités. L'onglet « Toutes »
montre en plus les autres cryptos de la plateforme, souvent récentes et peu échangées."""
import re

_LISTE = """BTC Bitcoin|ETH Ethereum|SOL Solana|BNB BNB|XRP XRP|ADA Cardano|DOGE Dogecoin|TRX Tron
LINK Chainlink|AVAX Avalanche|LTC Litecoin|DOT Polkadot|BCH Bitcoin Cash|XLM Stellar|SUI Sui|NEAR Near
UNI Uniswap|AAVE Aave|HBAR Hedera|ICP Internet Computer|ETC Ethereum Classic|FIL Filecoin|ATOM Cosmos
APT Aptos|ARB Arbitrum|OP Optimism|INJ Injective|TAO Bittensor|RENDER Render|FET Fetch.ai|ALGO Algorand
VET VeChain|SEI Sei|TIA Celestia|POL Polygon|ONDO Ondo|ENA Ethena|WLD Worldcoin|STX Stacks|IMX Immutable
GRT The Graph|LDO Lido|THETA Theta|SAND The Sandbox|MANA Decentraland|AXS Axie Infinity|CRV Curve
PENDLE Pendle|JUP Jupiter|PYTH Pyth|ZEC Zcash|DASH Dash|XTZ Tezos|IOTA Iota|NEO Neo|QNT Quant
SHIB Shiba Inu|PEPE Pepe|BONK Bonk|FLOKI Floki|WIF dogwifhat|HYPE Hyperliquid|STRK Starknet|PUMP Pump.fun
TRUMP Official Trump|SKY Sky|WLFI World Liberty|MORPHO Morpho|ZRO LayerZero|ETHFI ether.fi|EGLD MultiversX
GALA Gala|PENGU Pudgy Penguins|KAITO Kaito|BERA Berachain|ZK ZKsync|AXL Axelar|EIGEN EigenLayer|W Wormhole
JTO Jito|CKB Nervos|JST Just|VIRTUAL Virtuals|LUNC Terra Classic|ZEN Horizen|CAKE PancakeSwap|RAY Raydium
AR Arweave|NOT Notcoin|BLUR Blur|APE ApeCoin|KAVA Kava|ORDI Ordi|LUNA Terra|CFX Conflux|TRB Tellor
NMR Numeraire|S Sonic|CHZ Chiliz|GMX GMX|DYDX dYdX|SNX Synthetix|COMP Compound|YFI Yearn|SUSHI SushiSwap
1INCH 1inch|ENJ Enjin|ROSE Oasis|ZIL Zilliqa|KSM Kusama|RVN Ravencoin|ONT Ontology|QTUM Qtum|BAT Brave
ZRX 0x|ANKR Ankr|CELO Celo|GLM Golem|IOTX IoTeX|MINA Mina|FLOW Flow|RUNE THORChain|XPL Plasma|ASTER Aster
MON Monad|AERO Aerodrome|A Vaulta|SKL Skale|BAND Band|API3 API3|UMA UMA|KNC Kyber|MASK Mask Network
JASMY JasmyCoin|AUDIO Audius|SSV SSV Network|RPL Rocket Pool|LPT Livepeer|ENS Ethereum Name Service
ACH Alchemy Pay|COTI Coti|ONE Harmony|HOT Holo|WOO WOO|DCR Decred|SC Siacoin|DGB DigiByte|XEC eCash
NEXO Nexo|TWT Trust Wallet|CTSI Cartesi|DUSK Dusk|MANTRA Mantra|METIS Metis|MOVE Movement|IO io.net
LINEA Linea|AIXBT aixbt|NEIRO Neiro|TURBO Turbo|BOME Book of Meme|PEOPLE ConstitutionDAO|MEME Memecoin
USUAL Usual|SYRUP Maple|RSR Reserve Rights|SUPER SuperVerse|ILV Illuvium|YGG Yield Guild|MAGIC Treasure
ORCA Orca|JOE Trader Joe|PLUME Plume"""

NOMS = dict(c.split(" ", 1) for c in _LISTE.replace("\n", "|").split("|"))

_AUTRES = """ICX Icon|XMR Monero|KAS Kaspa|OKB OKB|CRO Cronos|TON Toncoin|BGB Bitget|MNT Mantle|PAXG PAX Gold
XAUT Tether Gold|IOST IOST|CELR Celer|TFUEL Theta Fuel|WIN WINkLink|CVC Civic|ARPA ARPA|RLC iExec|CHR Chromia
VTHO VeThor|SUN Sun|LSK Lisk|HIVE Hive|FTT FTX Token|SFP SafePal|DODO DODO|ALICE My Neighbor Alice|TLM Alien Worlds
FIDA Solana Name Service|C98 Coin98|WAXP WAX|GNO Gnosis|AGLD Adventure Gold|RAD Radworks|RARE SuperRare
AUCTION Bounce|AMP Amp|FLUX Flux|CVX Convex|SPELL Spell|BTTC BitTorrent|XNO Nano|T Threshold|ASTR Astar
GMT STEPN|STEEM Steem|OSMO Osmosis|LQTY Liquity|USTC TerraClassicUSD|GAS Gas|ID Space ID|EDU Open Campus
ARKM Arkham|CYBER Cyber|ARK Ark|ACE Fusionist|XAI Xai|MANTA Manta|ALT AltLayer|RONIN Ronin|RON Ronin|DYM Dymension
PIXEL Pixels|PORTAL Portal|AEVO Aevo|TNSR Tensor|SAGA Saga|REZ Renzo|BB BounceBit|LISTA Lista|BANANA Banana Gun
DOGS Dogs|CATI Catizen|HMSTR Hamster Kombat|SCR Scroll|COW CoW Protocol|CETUS Cetus|ACT Act I|ME Magic Eden
BIO Bio Protocol|COOKIE Cookie DAO|ANIME Animecoin|LAYER Solayer|RED RedStone|FORM Four|PARTI Particle
MUBARAK Mubarak|BABY Babylon|KERNEL KernelDAO|WCT WalletConnect|INIT Initia|SIGN Sign|HUMA Huma|SOPH Sophon
RESOLV Resolv|SPK Spark|NEWT Newton|SAHARA Sahara AI|LA Lagrange|TREE Treehouse|TOWNS Towns|PROVE Succinct
MITO Mitosis|SOMI Somnia|AVNT Avantis|ZKC Boundless|0G 0G|MIRA Mira|WAL Walrus|EUL Euler|KITE Kite|ALLO Allora
MET Meteora|TURTLE Turtle|PNUT Peanut|GOAT Goatseus Maximus|MEW cat in a dogs world|MOODENG Moo Deng|CORE Core
FLR Flare|CSPR Casper|LRC Loopring|NFT AINFT|GRASS Grass|PI Pi|ATH Aethir|ZETA ZetaChain|ZORA Zora|XCH Chia
ETHW EthereumPoW|VELO Velo|DEGEN Degen|VINE Vine|STORJ Storj|HNT Helium|EOS EOS|BAL Balancer|MKR Maker"""

NOMS_AFFICHES = {**dict(c.split(" ", 1) for c in _AUTRES.replace("\n", "|").split("|")), **NOMS}

# Monnaies stables, devises, et copies d'une crypto déjà dans la liste.
_EXCLUS = set("""USDC TUSD FDUSD USD1 BFUSD RLUSD XUSD USDE USDS RWUSD U USDP DAI USDD USDG PYUSD USAT USDY USDTB
USDR EUR EURI AEUR EURC EURQ KGST AUDM BRL1 TRY BRL GBP WBTC WBETH BNSOL BETH STETH JITOSOL OKSOL CMETH BBSOL
METH""".split())


def est_crypto(base, plateforme):
    """Écarte les stablecoins et les actions : NVDAB sur Binance, NVDAX sur Bybit."""
    if base in NOMS_AFFICHES:
        return True
    if base in _EXCLUS:
        return False
    fin = {"Binance": "B", "Bybit": "X"}.get(plateforme)
    return not (fin and len(base) > 2 and base.endswith(fin)) and not re.search(r"\d[LS]$|^X?TEST", base)
