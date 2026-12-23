"""Cryptos connues proposées dans l'application (toute autre crypto de Binance reste accessible par la
recherche). La liste est fixe, car les plus gros volumes de Binance mêlent aussi des actions, des
stablecoins et des jetons très récents."""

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
