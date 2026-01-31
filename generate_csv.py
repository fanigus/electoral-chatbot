import pdfplumber
import pandas as pd
import re
import os

def clean_num(text):
    if text is None: return 0
    cleaned = re.sub(r'[^\d]', '', str(text))
    return int(cleaned) if cleaned else 0

def clean_text(text):
    if not text: return ""
    return " ".join(str(text).split()).upper().strip()

def corriger_texte_vertical(texte):
    if not texte: return ""
    return texte.replace(" ", "")[::-1].strip()

def extract_to_csv(pdf_path, output_csv):
    all_data = []
    
    # État du parseur
    ctx = {
        "region": "INCONNUE",
        "circ_code": 0,
        "circ_name": "INCONNUE",
        "stats": {"nb_bv": 0, "inscrits": 0, "votants": 0}
    }
    elu_deja_trouve = False
    
    print(f"🚀 Extraction du fichier : {pdf_path}...")
    
    with pdfplumber.open(pdf_path) as pdf:
        for i, page in enumerate(pdf.pages):
            table = page.extract_table()
            if not table: continue
            
            # Sauter les en-têtes selon la page
            offset = 3 if i == 0 else 2
            
            for row in table[offset:]:
                r = [str(c).replace("\n", " ").strip() if c else "" for c in row]
                
                # Ignorer lignes vides ou totaux
                if not any(r) or "TOTAL" in r[0]: continue

                # 1. Mise à jour de la Région (Colonne 0)
                if r[0] and len(r[0]) > 3 and "CIRCONSCRIPTION" not in r[0]:
                    ctx["region"] = corriger_texte_vertical(r[0])

                # 2. Détection de changement de circonscription
                new_code = clean_num(r[1])
                is_elu = "ELU" in clean_text(r[15]) if len(r) > 15 else False

                # Cas A : Nouveau code détecté explicitement (Col 1)
                if new_code != 0 and new_code != ctx["circ_code"]:
                    ctx["circ_code"] = new_code
                    ctx["circ_name"] = clean_text(r[2]) if r[2] else ctx["circ_name"]
                    ctx["stats"] = {
                        "nb_bv": clean_num(r[3]),
                        "inscrits": clean_num(r[4]),
                        "votants": clean_num(r[5]),
                        "suffrages": clean_num(r[8]),
                        "bull_ets_nuls": clean_num(r[7]),
                        "nb_bulletins_blancs": clean_num(r[9]),
                        "taux_participation": float(clean_text(r[6]).replace("%", "").replace(",", ".")) if clean_text(r[6]) else 0.0,
                        "taux_blancs": float(clean_text(r[10]).replace("%", "").replace(",", ".")) if clean_text(r[10]) else 0.0
                    }
                    elu_deja_trouve = False
                
                # Cas B : Sécurité "Double Élu" pour les débordements (ex: Circ 5/6)
                elif is_elu and elu_deja_trouve:
                    ctx["circ_code"] += 1
                    ctx["circ_name"] = clean_text(r[2]) if r[2] else f"CIRCONSCRIPTION {ctx['circ_code']}"
                    elu_deja_trouve = False
                    print(f"⚠️ Correction : Passage forcé au code {ctx['circ_code']} (Double élu détecté)")

                # 3. Extraction du candidat (Nom en Col 12)
                cand_nom = clean_text(r[12]) if len(r) > 12 else ""
                
                if cand_nom and "CANDIDAT" not in cand_nom:
                    if is_elu: elu_deja_trouve = True
                    
                    all_data.append({
                        "region": ctx["region"],
                        "circ_code": ctx["circ_code"],
                        "circonscription": ctx["circ_name"],
                        "nb_bv": clean_num(r[3]),
                        "inscrits": ctx["stats"]["inscrits"],
                        "votants": ctx["stats"]["votants"],
                        "taux_participation": ctx["stats"]["taux_participation"],
                        "bull_ets_nuls": ctx["stats"]["bull_ets_nuls"],
                        "suffrages_exprimes": ctx["stats"]["suffrages"],
                        "nb_bulletins_blancs": ctx["stats"]["nb_bulletins_blancs"],
                        "taux_blancs": ctx["stats"]["taux_blancs"],
                        "parti": clean_text(r[11]),
                        "candidat": cand_nom,
                        "voix": clean_num(r[13]),
                        "taux_voix": float(clean_text(r[14]).replace("%", "").replace(",", ".")) if clean_text(r[14]) else 0.0,
                        "elu": "OUI" if is_elu else "NON"
                    })
            
            if i % 20 == 0:
                print(f"Page {i} traitée...")

    # Création du DataFrame
    df = pd.DataFrame(all_data)

    # 4. Post-traitement : Lissage des stats
    if not df.empty:
        cols_to_fix = ['nb_bv', 'inscrits', 'votants']
        df[cols_to_fix] = df.groupby('circ_code')[cols_to_fix].transform('max')

    # 5. Sauvegarde
    df.to_csv(output_csv, index=False, encoding='utf-8-sig')
    print(f"\n✅ Succès ! Fichier généré : {output_csv}")
    print(f"📊 Total de lignes : {len(df)}")

if __name__ == "__main__":
    PDF_INPUT = "EDAN_2025_RESULTAT_NATIONAL_DETAILS.pdf"
    CSV_OUTPUT = "elections_cote_divoire_2025.csv"
    
    if os.path.exists(PDF_INPUT):
        extract_to_csv(PDF_INPUT, CSV_OUTPUT)
    else:
        print(f"❌ Erreur : Le fichier {PDF_INPUT} est introuvable.")