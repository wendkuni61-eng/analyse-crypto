"""Compte démo : argent fictif, vrais prix. Aucun ordre n'est jamais envoyé à une plateforme.

Les trades suivent les règles du test sur l'historique (classe `Position`) : ordre limite,
frais, glissement sur le stop, sorties à parts égales, stop prioritaire en cas de doute.
Les bougies d'une minute sont relues depuis le dernier passage : un stop ou une sortie
touchés pendant que l'application était fermée sont donc bien pris en compte.
"""
import copy
import json
import os
import secrets
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

from .backtest import SEUIL_AUTO, SEUIL_GAIN, SEUIL_RISQUE, SEUIL_SANS_RISQUE, Position, intervalle_confiance, stop_securise
from .bourses import source_de
from .donnees import DUREES, HEURE, MINUTE, ErreurDonnees, normaliser_symbole
from .indicateurs import Bougie
from .moteur import HORIZONS, dimensionner
from .service import analyser_strategies, charger_preuves, lire_config
from .strategies import STRATEGIES
from .tri import retenues, trier

BOUGIES_VALIDITE = 10  # durée de vie d'un ordre manuel, en bougies d'entrée
PART_MINIMUM, PART_DEFAUT, PART_MAXIMUM = 1, 5, 10  # % du capital par trade automatique
TAILLE_MINIMUM = 10  # dollars
LEVIER_MAXIMUM = 50
JOUR = 24 * HEURE


def debut_bougie(temps, duree):
    # Les semaines de Binance commencent le lundi ; les unités d'entrée vont jusqu'au jour.
    return temps // duree * duree


def prix_liquidation(entree, sens, levier, config):
    """Estimation en marge isolée, sans le funding."""
    return max(0.0, entree * (1 - sens * (1 / levier - config["marge_maintenance_pct"] / 100)))


def plan_au_marche(plan, prix, sens, config):
    """Même stop et mêmes sorties, mais une entrée immédiate, légèrement moins bonne que le prix."""
    entree = prix * (1 + sens * config["glissement_stop_pct"] / 100)
    if sens * (entree - plan["stop"]) <= 0:
        raise ValueError("Le prix a déjà dépassé le stop : ce trade n'a plus de sens.")
    objectifs = [o for o in plan["objectifs"] if sens * (o["prix"] - entree) > 0]
    if not objectifs:
        raise ValueError("Le prix a déjà dépassé toutes les sorties : trop tard pour ce trade.")
    return {**plan, "entree_reference": entree, "zone_entree": [entree, entree],
            "objectifs": objectifs}


SUIVI_MAXIMUM = 100  # cryptos dans « Ma liste »


def nouvelle_marque():
    return secrets.token_hex(4)


class Demo:
    def __init__(self, source, fichier, horloge=lambda: int(time.time() * 1000)):
        self.source, self.fichier, self.horloge = source, fichier, horloge
        self.verrou = threading.RLock()
        self.actions = threading.RLock()  # une action et sa marque ne se séparent pas
        self.passage = threading.Lock()  # un seul passage à la fois
        self.erreur, self.arrete, self.preuves = None, False, charger_preuves()
        self.preuves_proteges, self.preuves_grandir = charger_preuves(True), charger_preuves(attendre=True)
        self.etat = self._neuf(1000)
        if fichier.exists():
            try:
                self.etat = json.loads(fichier.read_text(encoding="utf-8"))
                # Avant la version 1.14, il n'y avait qu'une stratégie.
                self.etat["auto"].setdefault("strategies", ["repli"])
                self.etat["auto"].setdefault("part", PART_DEFAUT)  # avant la 1.31
                self.etat["auto"].setdefault("tri", True)
                self.etat.setdefault("versions", [nouvelle_marque()])  # avant la 1.33
                self.etat.setdefault("modifie", 0)
                self.etat["auto"].setdefault("ailleurs", False)
                self.etat.setdefault("proteger", True)  # avant la 1.32
                self.etat.setdefault("attendre", False)  # avant la 1.35
                self.etat.setdefault("achats", [])  # avant la 1.23
                for a in self.etat["achats"]:  # avant les versions 1.24 et 1.25
                    for cle in ("stop", "vente", "sl", "tp", "motif"):
                        a.setdefault(cle, None)
                self.etat["auto"].setdefault("plateforme", "binance")  # seule avant la 1.18
                for t in self.etat["trades"]:
                    t.setdefault("strategie", "repli")
                    t.setdefault("plateforme", "binance")
            except ValueError:  # fichier abîmé : gardé de côté, jamais effacé
                os.replace(fichier, fichier.with_suffix(".abime.json"))

    def _neuf(self, capital):
        return {"capital_initial": capital, "debut": self.horloge(), "numero": 0, "trades": [], "achats": [],
                "proteger": True, "attendre": False, "versions": [nouvelle_marque()], "modifie": 0,
                "auto": {"actif": False, "mode": "spot", "symboles": [], "risque": 1.0, "part": PART_DEFAUT, "tri": True, "strategies": ["repli"],
                         "plateforme": "binance", "scans": {}, "ailleurs": False}}

    def arreter(self):
        """Une nouvelle version prend le relais : ce programme n'écrit plus dans le fichier."""
        with self.verrou:
            self.arrete = True

    def marquer(self):
        """Une action a changé le compte : l'autre appareil saura que celui-ci est plus récent."""
        with self.verrou:
            self.etat["versions"] = (self.etat["versions"] + [nouvelle_marque()])[-60:]
            self.etat["modifie"] = self.horloge()
            self._enregistrer()

    def _enregistrer(self):
        if self.arrete:
            return
        provisoire = self.fichier.with_suffix(".tmp")
        provisoire.write_text(json.dumps(self.etat, ensure_ascii=False), encoding="utf-8")
        os.replace(provisoire, self.fichier)

    # ---- compte ----
    def solde(self):
        return self.etat["capital_initial"] + sum(
            t["position"]["gain"] * t["quantite"] for t in self.etat["trades"] if t["position"]) + sum(
            a["gain"] for a in self.etat["achats"] if a["statut"] == "vendu")

    def _disponible(self):
        engagee = sum(t["marge"] * (t["position"]["reste"] if t["position"] else 1)
                      for t in self.etat["trades"] if t["statut"] in ("attente", "ouvert"))
        engagee += sum(a["montant"] for a in self.etat["achats"] if a["statut"] in ("attente", "detenu"))
        return self.solde() - engagee

    def _actif(self, symbole, mode, horizon, strategie):
        return next((t for t in self.etat["trades"] if t["statut"] in ("attente", "ouvert")
                     and (t["symbole"], t["mode"], t["horizon"], t["strategie"])
                     == (symbole, mode, horizon, strategie)), None)

    def _creer(self, symbole, mode, horizon, sens, plan, risque, valide, origine, expire,
               levier=None, mise=None, strategie="repli", plateforme="binance", pourcent=None):
        """Sans `levier`, le levier prudent du moteur. Sans `mise`, la taille suit le risque.

        `pourcent` : part du capital engagée (la mise en futures), quel que soit le risque.
        """
        config = {**lire_config(), "capital": self.solde(), "risque_pct": risque}
        if config["capital"] <= 0:
            raise ValueError("Le compte démo est vide. Réinitialisez-le.")
        mesure = dimensionner(plan["entree_reference"], plan["stop"], mode, config)
        entree, stop, liquidation = plan["entree_reference"], plan["stop"], None
        if pourcent:
            # Un trade trop petit est relevé au minimum, sans jamais dépasser la part maximale.
            levier_max = mesure["levier_max"]
            marge = max(config["capital"] * pourcent / 100, TAILLE_MINIMUM / levier_max)
            taille = marge * levier_max
            if marge > config["capital"] * PART_MAXIMUM / 100 + 1e-9:
                raise ValueError("Capital trop petit pour un trade automatique : il faut au moins 100 $.")
            if self._disponible() < config["capital"] * PART_MINIMUM / 100:
                raise ValueError("Plus assez d'argent disponible sur le compte démo.")
            mesure.update(perte_au_stop=taille * mesure["perte_au_stop"] / mesure["taille"],
                          taille=taille, marge=marge)
        if mode == "futures":
            mesure["levier_max"] = levier = levier or mesure["levier_max"]
            unitaire = mesure["perte_au_stop"] / mesure["taille"]  # par dollar de position
            taille = (mise * levier if mise else mesure["taille"] if pourcent else
                      min(config["capital"] * risque / 100 / unitaire, config["capital"] * levier))
            mesure.update(taille=taille, marge=taille / levier, perte_au_stop=taille * unitaire)
            liquidation = prix_liquidation(entree, sens, levier, config)
            if sens * (liquidation - stop) >= 0:  # liquidé avant d'atteindre le stop
                mesure["perte_au_stop"] = mesure["marge"]
            if mise and mise > self._disponible() + 1e-9:
                raise ValueError("Mise trop élevée : il reste "
                                 f"{max(0, self._disponible()):.2f} $ disponibles.".replace(".", ",", 1))
        # Comme sur un vrai compte, on ne peut pas engager plus que l'argent disponible.
        part = min(1, self._disponible() / mesure["marge"])
        if mesure["taille"] * part < TAILLE_MINIMUM:
            raise ValueError("Plus assez d'argent disponible sur le compte démo.")
        maintenant = self.horloge()
        self.etat["numero"] += 1
        trade = {
            "id": self.etat["numero"], "symbole": symbole, "mode": mode, "horizon": horizon,
            "plateforme": plateforme, "strategie": strategie, "sens": sens, "valide": valide, "origine": origine, "statut": "attente",
            "cree": maintenant, "expire": expire,
            "suivi": debut_bougie(maintenant, MINUTE) + MINUTE,
            "entree_reference": plan["entree_reference"], "zone_entree": plan["zone_entree"],
            "stop": plan["stop"], "objectifs": [o["prix"] for o in plan["objectifs"]],
            "taille": mesure["taille"] * part, "marge": mesure["marge"] * part,
            "levier": mesure["levier_max"], "perte_au_stop": mesure["perte_au_stop"] * part,
            "quantite": mesure["taille"] * part / plan["entree_reference"],
            "reduit": part < 1, "liquidation": liquidation,
            "liquide_avant_stop": liquidation is not None and sens * (liquidation - stop) >= 0, "position": None, "fin": None, "motif": None, "atteintes": 0,
        }
        self.etat["trades"].append(trade)
        if origine == "auto":
            self.marquer()
        return trade

    # ---- actions de l'utilisateur ----
    def ordre(self, symbole, mode, horizon, sens, risque, levier=None, mise=None, marche=False,
              strategie="repli", plateforme="binance"):
        """Ordre manuel. Les niveaux sont recalculés ici, pas repris de l'écran.

        `marche` ouvre la position tout de suite au prix du moment, au lieu d'attendre l'entrée.
        """
        symbole = normaliser_symbole(symbole)
        if mode not in ("spot", "futures") or horizon not in HORIZONS or sens not in (1, -1) \
                or strategie not in STRATEGIES:
            raise ValueError("Demande invalide.")
        source = source_de(self.source, plateforme)
        deja = "Un trade démo est déjà en cours sur cette crypto, avec cet horizon et cette stratégie."
        if self._actif(symbole, mode, horizon, strategie):
            raise ValueError(deja)
        config = lire_config()
        prix, analyses = analyser_strategies(source, symbole, mode, config, (horizon,),
                                             (strategie,), True)
        a = analyses[strategie, horizon]
        if isinstance(a, str):
            raise ValueError(a)
        valide = a["plan"] is not None
        if valide:
            sens, plan = (1 if "long" in a["decision"] else -1), a["plan"]
        else:
            if any(x.get("a_attendre") for x in a["scenarios"]):
                raise ValueError("Cette stratégie n'a pas encore donné de signal : attendez-le.")
            plan = next((x["plan"] for x in a["scenarios"] if x["sens"] == sens), None)
            if not plan:
                raise ValueError("Aucun niveau à essayer dans ce sens.")
        if marche:
            plan, valide = plan_au_marche(plan, prix, sens, config), False
        duree = DUREES[HORIZONS[horizon][1]]
        with self.verrou:
            if self._actif(symbole, mode, horizon, strategie):
                raise ValueError(deja)
            t = self._creer(symbole, mode, horizon, sens, plan, risque, valide, "manuel",
                            debut_bougie(self.horloge(), duree) + (BOUGIES_VALIDITE + 1) * duree,
                            levier, mise, strategie, plateforme)
            t["marche"] = marche
            if marche:
                x = plan["entree_reference"]
                t["position"] = vars(self._ouvrir(t, Bougie(self.horloge(), x, x, x, x, 0), config))
            self._enregistrer()
            return t["id"]

    def fermer(self, numero):
        """Annule un ordre en attente, ou ferme une position au prix du moment."""
        with self.passage:
            with self.verrou:
                t = next((t for t in self.etat["trades"] if t["id"] == numero), None)
                if not t or t["statut"] not in ("attente", "ouvert"):
                    raise ValueError("Ce trade n'est plus en cours.")
            prix = source_de(self.source, t["plateforme"]).prix(t["symbole"], t["mode"]) if t["position"] else None
            with self.verrou:
                if t["position"]:
                    p = self._position(t)
                    p._sortir(prix, p.reste)
                    t["position"] = vars(p)
                    self._terminer(t, "ferme", "fermé à la main", self.horloge())
                else:
                    self._terminer(t, "annule", "annulé à la main", self.horloge())
                self._enregistrer()

    # ---- achats libres (spot) : au marché, limite ou stop limite ----
    @staticmethod
    def _verifier_ordre(sens, prix, limite, stop):
        """Un stop limite d'achat se place au-dessus du prix, un stop limite de vente en dessous."""
        if stop is None:
            return
        if limite is None:
            raise ValueError("Indiquez aussi le prix limite.")
        if sens * (stop - prix) <= 0:
            raise ValueError("Le stop doit être au-dessus du prix actuel." if sens == 1 else
                             "Le stop doit être en dessous du prix actuel.")
        if sens * (limite - stop) < 0:
            raise ValueError("Le prix limite doit être égal ou supérieur au stop." if sens == 1 else
                             "Le prix limite doit être égal ou inférieur au stop.")

    @staticmethod
    def _execution(o, b, sens, glissement):
        """Prix d'exécution d'un ordre pendant une bougie, ou None. `sens` : 1 achat, -1 vente.

        Stop limite : le stop touché met en place l'ordre limite. Si le marché saute au-delà de
        la limite, l'ordre reste en attente, comme sur une vraie plateforme.
        """
        meilleur = min if sens == 1 else max
        if o["stop"] is not None and not o.get("declenche"):
            if sens * ((b.haut if sens == 1 else b.bas) - o["stop"]) < 0:
                return None
            o["declenche"] = True
            if sens * (b.ouverture - o["stop"]) < 0:  # stop traversé pendant la bougie
                return meilleur(o["stop"] * (1 + sens * glissement), o["limite"])
        if sens * ((b.bas if sens == 1 else b.haut) - o["limite"]) <= 0:
            return meilleur(b.ouverture, o["limite"])
        return None

    @staticmethod
    def _verifier_sltp(sl, tp, bas, haut):
        """`bas` et `haut` : prix d'achat le plus bas et le plus haut possibles."""
        if sl is not None and sl >= bas:
            raise ValueError("Le stop loss doit être en dessous du prix.")
        if tp is not None and tp <= haut:
            raise ValueError("Le take profit doit être au-dessus du prix.")

    @staticmethod
    def _protection(sl, tp, temps, suivi):
        return {"sl": sl, "tp": tp, "stop": None, "limite": None, "cree": temps, "suivi": suivi}

    @staticmethod
    def _sortie_sltp(o, b, glissement, entree=False):
        """(prix, motif) si le stop loss ou le take profit est touché, sinon None.

        Dans la même bougie, le stop loss est supposé touché en premier. `entree` : bougie de
        l'achat, où l'on ne sait pas si le plus haut est venu après ; seul le stop loss compte.
        """
        sl, tp = o["sl"], o["tp"]
        if not entree and tp is not None and b.ouverture >= tp:
            return b.ouverture, "take profit touché"
        if sl is not None and b.bas <= sl:
            return min(b.ouverture, sl) * (1 - glissement), "stop loss touché"
        if not entree and tp is not None and b.haut >= tp:
            return tp, "take profit touché"
        return None

    def acheter(self, symbole, montant, limite=None, plateforme="binance", stop=None,
                sl=None, tp=None):
        """Paie `montant` dollars, frais compris. `limite` : prix maximum accepté.

        Avec `stop`, l'ordre limite ne part que si le prix monte jusqu'au stop.
        `sl` et `tp` se mettent en place dès que la crypto est achetée.
        """
        symbole = normaliser_symbole(symbole)
        prix = source_de(self.source, plateforme).prix(symbole, "spot")
        config = lire_config()
        self._verifier_ordre(1, prix, limite, stop)
        entree = min(prix, limite or prix)
        self._verifier_sltp(sl, tp, stop or entree, limite if stop else entree)
        with self.verrou:
            if montant > self._disponible() + 1e-9:
                raise ValueError(f"Il reste seulement {max(0, self._disponible()):.2f} $ disponibles "
                                 "sur le compte démo.".replace(".", ",", 1))
            maintenant = self.horloge()
            self.etat["numero"] += 1
            a = {"id": self.etat["numero"], "symbole": symbole, "plateforme": plateforme,
                 "montant": montant, "limite": limite, "stop": stop, "statut": "attente",
                 "cree": maintenant, "suivi": debut_bougie(maintenant, MINUTE) + MINUTE,
                 "prix_achat": None, "quantite": None, "achete_le": None, "vente": None,
                 "sl": sl, "tp": tp, "motif": None, "prix_vente": None, "fin": None, "gain": 0}
            self.etat["achats"].append(a)
            if stop is None and (limite is None or limite >= prix):
                immediat = prix * (1 + config["glissement_stop_pct"] / 100)
                self._acheter_a(a, min(immediat, limite or immediat), maintenant, config)
            self._enregistrer()
            return a["id"]

    def _acheter_a(self, a, prix, temps, config):
        a.update(statut="detenu", prix_achat=prix, achete_le=temps,
                 quantite=a["montant"] * (1 - config["frais_pct"]["spot"] / 100) / prix)
        if a["sl"] is not None or a["tp"] is not None:
            a["vente"] = self._protection(a["sl"], a["tp"], temps, a["suivi"])
        elif self.etat["proteger"]:
            a["vente"] = self._garde(temps, a["suivi"])

    @staticmethod
    def _vendre_a(a, prix, temps, config, motif=None):
        a.update(statut="vendu", motif=motif, prix_vente=prix, fin=temps, gain=a["quantite"] * prix
                 * (1 - config["frais_pct"]["spot"] / 100) - a["montant"])

    def _achat_en_cours(self, numero):
        a = next((a for a in self.etat["achats"] if a["id"] == numero), None)
        if not a or a["statut"] not in ("attente", "detenu"):
            raise ValueError("Cet achat n'est plus en cours.")
        return a

    def vendre(self, numero, limite=None, stop=None):
        """Annule un achat en attente, ou vend toute la quantité : tout de suite, ou par un ordre."""
        with self.passage:
            a = self._achat_en_cours(numero)
            ordre = limite is not None or stop is not None
            if a["statut"] == "attente":
                if ordre:
                    raise ValueError("Cette crypto n'est pas encore achetée.")
                with self.verrou:
                    a.update(statut="annule", fin=self.horloge())
                    self._enregistrer()
                return
            if ordre and a["vente"] and not self._est_sltp(a["vente"]):
                raise ValueError("Un ordre de vente est déjà en place : annulez-le d'abord.")
            prix = source_de(self.source, a["plateforme"]).prix(a["symbole"], "spot")
            config = lire_config()
            self._verifier_ordre(-1, prix, limite, stop)
            with self.verrou:
                maintenant = self.horloge()
                if stop is None and (limite is None or limite <= prix):
                    immediat = prix * (1 - config["glissement_stop_pct"] / 100)
                    self._vendre_a(a, max(immediat, limite or 0), maintenant, config,
                                   "vendu à la main")
                else:
                    avant = a["vente"] or {}  # le meilleur gain déjà atteint reste connu
                    a["vente"] = {"limite": limite, "stop": stop, "cree": maintenant,
                                  "suivi": debut_bougie(maintenant, MINUTE) + MINUTE,
                                  **{k: avant[k] for k in ("pic", "risque") if k in avant}}
                self._enregistrer()

    @staticmethod
    def _est_sltp(o):
        return o.get("sl") is not None or o.get("tp") is not None or o.get("garde", False)

    def proteger(self, numero, sl=None, tp=None):
        """Place ou modifie le stop loss et le take profit d'une crypto achetée."""
        with self.passage:
            a = self._achat_en_cours(numero)
            if a["statut"] != "detenu":
                raise ValueError("Cette crypto n'est pas encore achetée.")
            if sl is None and tp is None:
                raise ValueError("Indiquez un stop loss, un take profit, ou les deux.")
            if a["vente"] and not self._est_sltp(a["vente"]):
                raise ValueError("Un ordre de vente est déjà en place : annulez-le d'abord.")
            prix = source_de(self.source, a["plateforme"]).prix(a["symbole"], "spot")
            self._verifier_sltp(sl, tp, prix, prix)
            with self.verrou:
                t = self.horloge()
                a["vente"] = self._protection(sl, tp, t, debut_bougie(t, MINUTE) + MINUTE)
                self._enregistrer()

    def annuler_vente(self, numero):
        """Retire l'ordre de vente en attente ; la crypto reste achetée."""
        with self.passage, self.verrou:
            a = self._achat_en_cours(numero)
            if not a["vente"]:
                raise ValueError("Aucun ordre de vente en attente.")
            a["vente"] = None
            self._enregistrer()

    def _avancer_achat(self, a, o, b, glissement, config):
        """Applique une bougie terminée à un ordre d'achat ou de vente."""
        fin, sortie = o["suivi"], None
        if o is a:
            prix = self._execution(o, b, 1, glissement)
            if prix is None:
                return
            self._acheter_a(a, prix, fin, config)
            if a["vente"]:
                sortie = self._sortie_sltp(a["vente"], b, glissement, entree=True)
        elif self._est_sltp(o):
            sortie = self._sortie_sltp(o, b, glissement)
            if not sortie and self.etat["proteger"]:
                sortie = self._securiser_achat(a, o, b, glissement, config)
        else:
            prix = self._execution(o, b, -1, glissement)
            sortie = prix and (prix, "stop limit exécuté" if o["stop"] else "sell limit exécuté")
            if not sortie and self.etat["proteger"] and not o.get("declenche"):
                sortie = self._securiser_achat(a, o, b, glissement, config)
        if sortie:
            self._vendre_a(a, sortie[0], fin, config, sortie[1])
            if o.get("securise") and sortie[1] == "stop loss touché" and a["gain"] > 0:
                a["motif"] = "gain sécurisé"

    def _garde(self, temps, suivi):
        """Suivi d'un achat sans stop loss ni take profit, pour sécuriser son gain."""
        return self._protection(None, None, temps, suivi) | {"garde": True}

    def _securiser_achat(self, a, o, b, glissement, config):
        """Remonte le stop loss d'un achat en gain, ou en place un s'il n'y en a pas.

        Un ordre de vente est alors remplacé : le sell limit devient le take profit, le stop limit
        laisse sa place au stop loss, plus haut que lui.
        """
        sl, tp = o.get("sl") or o["stop"], o.get("tp") or (None if o["stop"] else o["limite"])
        e, frais = a["prix_achat"], config["frais_pct"]["spot"] / 100
        o.setdefault("risque", e - sl + frais * (e + sl) if sl is not None and sl < e else None)
        o["pic"] = max(o.get("pic", 0), b.haut - e)
        seuil = SEUIL_GAIN if not self.etat["attendre"] else SEUIL_RISQUE if o["risque"] else SEUIL_SANS_RISQUE
        stop = stop_securise(1, e, o["pic"], o["risque"], frais, glissement, seuil)
        # Le prix doit être au-dessus du niveau : jamais de vente à un prix que le marché n'offre plus.
        if stop is not None and b.haut > stop and (sl is None or stop > sl) and (tp is None or stop < tp):
            o.update(sl=stop, tp=tp, stop=None, limite=None, securise=True)
            if b.cloture <= stop:  # la clôture vient après le plus haut : stop retraversé
                return stop * (1 - glissement), "stop loss touché"
        return None

    def suivre_achats(self):
        """Exécute les ordres d'achat et de vente touchés, même application fermée."""
        config, panne = lire_config(), None
        glissement = config["glissement_stop_pct"] / 100
        with self.verrou:
            achats = [a for a in self.etat["achats"] if a["statut"] in ("attente", "detenu")]
            for a in achats:
                if a["statut"] == "detenu" and not a["vente"] and self.etat["proteger"]:
                    t = self.horloge()
                    a["vente"] = self._garde(t, debut_bougie(t, MINUTE) + MINUTE)
        # Un achat exécuté peut enchaîner sur son stop loss dans les bougies suivantes.
        ordre = lambda a: a if a["statut"] == "attente" else a["vente"] if a["statut"] == "detenu" else None
        for a in achats:
            while (o := ordre(a)) and o["suivi"] + MINUTE <= self.horloge():
                unite, debut, fin = self._tranche(o, self.horloge())
                try:
                    bougies = source_de(self.source, a["plateforme"]).depuis(
                        a["symbole"], unite, "spot", debut, fin)
                except ErreurDonnees as e:
                    panne = e
                    break
                with self.verrou:
                    for b in bougies:
                        o = ordre(a)
                        if not o:
                            break
                        if b.temps >= o["suivi"]:
                            o["suivi"] = b.temps + DUREES[unite]
                            self._avancer_achat(a, o, b, glissement, config)
                    self._enregistrer()
                if not bougies:
                    break
        if panne:
            raise panne

    def _fermes(self):
        """Trades démo terminés qui jugent une stratégie, avec leur résultat en fois le risque."""
        return [{**t, "r": t["position"]["gain"] / t["position"]["perte_prevue"]}
                for t in self.etat["trades"]
                if t["statut"] == "ferme" and t["valide"] and not t.get("liquide_avant_stop")]

    def _preuves(self):
        """Tests passés qui correspondent au réglage : avec ou sans sécurisation des gains."""
        if not self.etat["proteger"]:
            return self.preuves
        return self.preuves_grandir if self.etat["attendre"] else self.preuves_proteges

    def securiser(self, actif, attendre=None):
        """Active ou coupe la sécurisation, tôt ou plus tard (`attendre`). Un stop déjà remonté le reste."""
        attendre = self.etat["attendre"] if attendre is None else bool(attendre)
        with self.passage, self.verrou:
            if (self.etat["proteger"], self.etat["attendre"]) != (bool(actif), attendre):
                self.etat.update(proteger=bool(actif), attendre=attendre)
                self.etat["auto"]["scans"] = {}  # le tri peut retenir d'autres stratégies
                self._annuler_ecartes()
                self._enregistrer()

    def _annuler_ecartes(self):
        auto = self.etat["auto"]
        choix = self._choix(auto)
        for t in self.etat["trades"]:
            if (not (auto["actif"] or auto["ailleurs"]) or (t["strategie"], t["horizon"]) not in choix) \
                    and t["statut"] == "attente" and t["origine"] == "auto":
                self._terminer(t, "annule", "stratégie arrêtée", self.horloge())

    def _choix(self, auto):
        """Couples (stratégie, horizon) suivis par l'automatique."""
        if auto["tri"]:
            return retenues(self._preuves(), auto["mode"], self._fermes())
        return {(s, h) for s in auto["strategies"] for h in HORIZONS}

    def regler_auto(self, actif, mode, symboles, risque, strategies=("repli",),
                    plateforme="binance", part=None, tri=None):
        if mode not in ("spot", "futures") or not 0 < len(symboles) <= SUIVI_MAXIMUM \
                or (actif and not strategies) or not PART_MINIMUM <= (part or PART_DEFAUT) <= PART_MAXIMUM:
            raise ValueError("Demande invalide.")
        source_de(self.source, plateforme)
        symboles = [normaliser_symbole(s) for s in symboles]
        with self.verrou:
            auto = self.etat["auto"]
            if actif and (not auto["actif"] or auto["mode"] != mode or auto["plateforme"] != plateforme
                          or set(strategies) - set(auto["strategies"])):
                auto["scans"] = {}  # premier passage tout de suite
            auto["ailleurs"] = False  # réglée ici : l'autre appareil s'arrêtera
            auto.update(actif=bool(actif), mode=mode, plateforme=plateforme, symboles=symboles, risque=risque,
                        strategies=[s for s in STRATEGIES if s in strategies])
            auto["part"] = part or auto["part"]
            if tri is not None and tri != auto["tri"]:
                auto.update(tri=tri, scans={})
            self._annuler_ecartes()
            self._enregistrer()

    def reinitialiser(self, capital):
        with self.passage, self.verrou:
            versions, self.etat = self.etat["versions"], self._neuf(capital)
            self.etat["versions"] = versions  # l'autre appareil recommencera aussi à zéro
            self._enregistrer()

    # ---- suivi des prix ----
    @staticmethod
    def _position(t):
        p = Position.__new__(Position)
        p.__dict__.update(copy.deepcopy(t["position"]))
        return p

    @staticmethod
    def _terminer(t, statut, motif, temps):
        t.update(statut=statut, motif=motif, fin=temps)

    @staticmethod
    def _ouvrir(t, b, config):
        s = t["sens"]
        plan = {**t, "objectifs": [{"prix": x} for x in t["objectifs"]]}
        p = Position(plan, b, s, config["frais_pct"][t["mode"]] / 100,
                     config["glissement_stop_pct"] / 100, config["capital"])
        t["statut"] = "ouvert"
        if t["mode"] == "futures":
            t["liquidation"] = prix_liquidation(p.entree, s, t["levier"], config)
            if s * (t["liquidation"] - p.stop) >= 0:
                p.stop, p.perte_prevue = t["liquidation"], t["marge"] / t["quantite"]
        return p

    def _avancer(self, t, b, duree, config):
        """Applique une bougie terminée à un trade."""
        s, fin = t["sens"], b.temps + duree
        extreme = b.bas if s == 1 else b.haut
        if t["statut"] == "attente":
            if b.temps >= t["expire"]:
                return self._terminer(t, "annule", "prix d'entrée jamais atteint", b.temps)
            t["suivi"] = fin
            if s * (extreme - t["entree_reference"]) > 0:
                return None
            if s * (b.ouverture - t["stop"]) <= 0:
                return self._terminer(t, "annule", "prix déjà au-delà du stop", fin)
            p, entree = self._ouvrir(t, b, config), True
        else:
            p, entree = self._position(t), False
            t["suivi"] = fin
        stop, avant = s * (extreme - p.stop) <= 0, len(p.objectifs)
        gain, reste = p.gain, p.reste
        p.proteger, p.seuil = self.etat["proteger"], \
            SEUIL_RISQUE if self.etat["attendre"] else SEUIL_AUTO if t["origine"] == "auto" else SEUIL_GAIN
        ferme = p.suivre(b, entree=entree)
        liquide = False
        if stop and t["mode"] == "futures":
            # Marge isolée : une liquidation coûte toute la mise encore engagée, jamais plus.
            mise = reste * t["marge"] / t["quantite"]
            liquide = p.stop == t.get("liquidation") or gain - p.gain > mise
            if liquide:
                p.gain = gain - mise
        if not stop and not p.repris:
            t["atteintes"] += avant - len(p.objectifs)
        t["position"] = vars(p)
        if ferme:
            self._terminer(t, "ferme", "liquidé : mise perdue" if liquide else
                           "gain sécurisé" if (stop or p.repris) and p.protege and p.gain > 0 else
                           "stop touché" if stop else "toutes les sorties atteintes", fin)
        return None

    def _tranche(self, t, maintenant):
        """Prochaine série de bougies à lire : la minute, ou l'heure après une longue absence."""
        debut = t["suivi"]
        if maintenant - debut > 2 * JOUR:
            if debut % HEURE == 0:
                return "1h", debut, None
            return "1m", debut, debut_bougie(debut, HEURE) + HEURE - 1
        return "1m", debut, None

    def suivre(self):
        config = lire_config()
        with self.verrou:
            actifs = [t for t in self.etat["trades"] if t["statut"] in ("attente", "ouvert")]
        panne = None
        for t in actifs:
            while t["statut"] in ("attente", "ouvert"):
                maintenant = self.horloge()
                if t["suivi"] + MINUTE > maintenant:
                    break
                unite, debut, fin = self._tranche(t, maintenant)
                try:
                    bougies = source_de(self.source, t["plateforme"]).depuis(
                        t["symbole"], unite, t["mode"], debut, fin)
                except ErreurDonnees as e:  # les trades des autres plateformes restent suivis
                    panne = e
                    break
                with self.verrou:
                    for b in bougies:
                        if t["statut"] not in ("attente", "ouvert"):
                            break
                        if b.temps >= t["suivi"]:
                            self._avancer(t, b, DUREES[unite], config)
                    # Marché arrêté : l'ordre expire même sans nouvelle bougie.
                    if not bougies and t["statut"] == "attente" and maintenant >= t["expire"] + HEURE:
                        self._terminer(t, "annule", "prix d'entrée jamais atteint", t["expire"])
                    self._enregistrer()
                if not bougies:
                    break
        if panne:
            raise panne

    # ---- stratégie automatique ----
    def strategie(self):
        """À chaque clôture de bougie, place les trades validés, comme dans le test."""
        with self.verrou:
            auto = copy.deepcopy(self.etat["auto"])
            choix = self._choix(auto) if auto["actif"] else ()
        if not auto["actif"]:
            return
        if not choix:
            self.erreur = "Aucune stratégie ne réussit les tests : l'automatique attend."
            return
        strategies = tuple(s for s in STRATEGIES if any(s == x for x, _ in choix))
        maintenant = self.horloge()
        a_faire = [h for h in HORIZONS if any(h == x for _, x in choix) and auto["scans"].get(h, 0)
                   < debut_bougie(maintenant, DUREES[HORIZONS[h][1]])]
        if not a_faire:
            return
        reussis, derniere = 0, None

        def lire(symbole):
            try:
                return analyser_strategies(source_de(self.source, auto["plateforme"]), symbole,
                                           auto["mode"], lire_config(), tuple(a_faire),
                                           strategies)[1]
            except ErreurDonnees as e:
                return e
        with ThreadPoolExecutor(4) as pool:
            lectures = list(pool.map(lire, auto["symboles"]))
        for symbole, analyses in zip(auto["symboles"], lectures):
            if isinstance(analyses, ErreurDonnees):
                derniere = analyses
                continue
            reussis += 1
            with self.verrou:
                if not self.etat["auto"]["actif"] or any(
                        self.etat["auto"][k] != auto[k] for k in ("mode", "strategies", "plateforme", "tri")):
                    return
                for (st, h), a in analyses.items():
                    if (st, h) not in choix or isinstance(a, str) or not a["plan"] or self._actif(symbole, auto["mode"], h, st):
                        continue
                    duree = DUREES[HORIZONS[h][1]]
                    try:
                        self._creer(symbole, auto["mode"], h, 1 if "long" in a["decision"] else -1,
                                    a["plan"], auto["risque"], True, "auto",
                                    debut_bougie(maintenant, duree) + duree, strategie=st, plateforme=auto["plateforme"],
                                    pourcent=self.etat["auto"]["part"])
                    except ValueError as e:  # plus d'argent disponible
                        self.erreur = str(e)
        if not reussis and derniere:
            raise derniere
        with self.verrou:
            for h in a_faire:
                self.etat["auto"]["scans"][h] = maintenant
            self._enregistrer()

    def passer(self):
        with self.passage:
            self.erreur = None
            # Une plateforme en panne n'empêche pas de suivre les autres ordres.
            for etape in (self.suivre, self.suivre_achats, self.strategie):
                try:
                    etape()
                except ErreurDonnees as e:
                    self.erreur = str(e)

    def relancer(self):
        """Un passage tout de suite, sans faire attendre l'écran."""
        threading.Thread(target=self.passer, daemon=True).start()

    def demarrer(self):
        def boucle():
            while True:
                try:
                    self.passer()
                except Exception:  # le compte démo ne doit jamais arrêter l'application
                    traceback.print_exc()
                    self.erreur = "Erreur interne du compte démo."
                time.sleep(15)
        threading.Thread(target=boucle, daemon=True).start()

    # ---- affichage ----
    def resume(self):
        with self.verrou:
            etat, solde, disponible = copy.deepcopy(self.etat), self.solde(), self._disponible()
            juges = self._fermes()
        ouverts = {(t["plateforme"], t["mode"], t["symbole"]) for t in etat["trades"]
                   if t["statut"] in ("attente", "ouvert")}
        ouverts |= {(a["plateforme"], "spot", a["symbole"]) for a in etat["achats"]
                    if a["statut"] in ("attente", "detenu")}
        prix = {}
        for pf in {o[0] for o in ouverts}:
            source = source_de(self.source, pf)
            spot = sorted(s for q, m, s in ouverts if (q, m) == (pf, "spot"))
            try:
                if spot:
                    prix.update({(pf, "spot", m["symbole"]): m["prix"] for m in source.marches(spot)})
                for q, m, s in ouverts:
                    if (q, m) == (pf, "futures"):
                        prix[q, m, s] = source.prix(s, m)
            except ErreurDonnees:
                pass  # les gains en cours s'affichent sans valeur
        latent = 0
        for t in etat["trades"]:
            p = t["position"]
            t["prix"] = prix.get((t["plateforme"], t["mode"], t["symbole"]))
            t["gain"] = p["gain"] * t["quantite"] if p else 0
            t["r"] = p["gain"] / p["perte_prevue"] if p else None
            t["entree"] = p["entree"] if p else None
            t["securise"] = bool(p and p.get("protege"))
            if t["securise"]:
                t["stop"] = p["stop"]
            t["prochaine"] = (p["objectifs"][0] if p and p["objectifs"] else
                              t["objectifs"][0] if not p else None)
            if t["statut"] == "ouvert" and t["prix"] is not None:
                en_cours = p["reste"] * (t["sens"] * (t["prix"] - p["entree"])
                                         - p["frais"] * (p["entree"] + t["prix"])) * t["quantite"]
                latent += en_cours
                t["gain"] += en_cours
            t["ouvert_le"] = p["debut"] if p else None
        frais = lire_config()["frais_pct"]["spot"] / 100
        for a in etat["achats"]:
            a["prix"] = prix.get((a["plateforme"], "spot", a["symbole"]))
            a["valeur"] = None
            if a["statut"] == "detenu" and a["prix"] is not None:
                a["valeur"] = a["quantite"] * a["prix"] * (1 - frais)
                a["gain"] = a["valeur"] - a["montant"]
                latent += a["gain"]
        vendus = [a for a in etat["achats"] if a["statut"] == "vendu"]
        fermes = sorted((t for t in etat["trades"] if t["statut"] == "ferme"),
                        key=lambda t: t["fin"])

        def bilan(trades):
            rs = [t["r"] for t in trades]
            if not rs:
                return {"trades": 0}
            return {"trades": len(rs), "gagnants": sum(r > 0 for r in rs),
                    "r_moyen": sum(rs) / len(rs), "gain": sum(t["gain"] for t in trades),
                    "ic95": intervalle_confiance([{"debut": t["ouvert_le"], "r": t["r"]}
                                                  for t in trades]) if len(rs) >= 100 else None}

        # Une liquidation avant le stop vient du levier choisi, pas de la stratégie.
        suivie = lambda t: t["valide"] and not t.get("liquide_avant_stop")
        strategie = [t for t in fermes if suivie(t)]
        courbe, total = [[etat["debut"], etat["capital_initial"]]], etat["capital_initial"]
        for t in sorted(fermes + vendus, key=lambda t: t["fin"]):
            total += t["gain"]
            courbe.append([t["fin"], total])
        retirer = ("position", "quantite", "suivi", "cree")
        nettoyer = lambda ts: [{k: v for k, v in t.items() if k not in retirer} for t in ts]
        return {
            "capital_initial": etat["capital_initial"], "debut": etat["debut"],
            "valeur": solde + latent, "solde": solde, "disponible": max(0, disponible),
            "auto": {k: etat["auto"][k] for k in ("actif", "mode", "plateforme", "risque", "part", "tri", "strategies", "ailleurs")}
                    | {"cryptos": len(etat["auto"]["symboles"]),
                       "choix": {m: trier(self._preuves(), m, juges) for m in ("spot", "futures")}},
            "proteger": etat["proteger"], "attendre": etat["attendre"], "erreur": self.erreur, "courbe": courbe,
            "en_cours": nettoyer(t for t in etat["trades"] if t["statut"] in ("attente", "ouvert")),
            "achats": [a for a in etat["achats"] if a["statut"] in ("attente", "detenu")],
            "vendus": vendus[::-1][:200],
            "fermes": nettoyer(fermes[::-1][:200]),
            "annules": sum(t["statut"] == "annule" for t in etat["trades"]),
            "strategie": bilan(strategie),
            "horizons": {h: bilan([t for t in strategie if t["horizon"] == h]) for h in HORIZONS},
            "strategies": {s: {**bilan([t for t in strategie if t["strategie"] == s]), "horizons": {
                h: bilan([t for t in strategie if (t["strategie"], t["horizon"]) == (s, h)])
                for h in HORIZONS}} for s in STRATEGIES},
            "essais": bilan([t for t in fermes if not suivie(t)]),
        }
