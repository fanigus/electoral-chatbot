import pdfplumber
import pandas as pd
import duckdb
import re

def clean_num(text):
    if text is None: return 0
    cleaned = re.sub(r"[^\d]", "", str(text))
    return int(cleaned) if cleaned else 0

def clean_text(text):
    if not text: return ""
    return " ".join(str(text).split()).upper().strip()

def corriger_texte_vertical(texte):
    if not texte: return ""
    return texte.replace(" ", "")[::-1].strip()

def process_election_pdf(pdf_path):
    records = []
    ctx = {
        "region": "INCONNUE",
        "circ_code": 0,
        "circ_name": "INCONNUE",
        "stats": {"inscrits": 0, "votants": 0, "suffrages": 0}
    }
    elu_trouve_dans_ce_bloc = False

    print(f"Extraction du PDF : {pdf_path}")

    with pdfplumber.open(pdf_path) as pdf:
        for page_idx, page in enumerate(pdf.pages, start=1):
            table = page.extract_table()
            if not table: continue

            offset = 3 if page_idx == 1 else 2
            for row in table[offset:]:
                r = [str(c).replace("\n", " ").strip() if c else "" for c in row]
                if not any(r) or "TOTAL" in r[0]: continue

                # 1. RÉGION
                if r[0] and len(r[0]) > 3 and "CIRCONSCRIPTION" not in r[0]:
                    ctx["region"] = corriger_texte_vertical(r[0])

                # 2. LOGIQUE DE RUPTURE (Code ou Double Elu)
                new_code = clean_num(r[1])
                is_elu = "ELU(E)" in clean_text(r[15])

                # Changement par code explicite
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
                        "taux_blancs": clean_text(r[10])
                    }
                    elu_trouve_dans_ce_bloc = False
                
                # Changement par détection de "Double Elu" (Bug PDF)
                elif is_elu and elu_trouve_dans_ce_bloc:
                    ctx["circ_code"] += 1
                    ctx["circ_name"] = clean_text(r[2]) if r[2] else f"CIRCONSCRIPTION {ctx['circ_code']}"
                    # On essaye de choper les stats sur cette ligne si elles existent
                    if clean_num(r[4]) > 0:
                        ctx["stats"]["inscrits"] = clean_num(r[4])
                    elu_trouve_dans_ce_bloc = False
                    print(f"Débordement détecté ! Passage forcé au code {ctx['circ_code']}")

                # 3. EXTRACTION DU CANDIDAT
                cand_nom = clean_text(r[12])
                if cand_nom and "CANDIDAT" not in cand_nom:
                    if is_elu: elu_trouve_dans_ce_bloc = True
                    
                    records.append({
                        "region": ctx["region"],
                        "circ_code": ctx["circ_code"],
                        "circonscription": ctx["circ_name"],
                        "nb_bv": ctx["stats"]["nb_bv"],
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

    df = pd.DataFrame(records)
    
    # 4. POST-TRAITEMENT (Uniquement si données extraites)
    if not df.empty:
        for col in ["inscrits", "votants", "suffrages_exprimes"]:
            if col in df.columns:
                df[col] = df.groupby("circ_code")[col].transform("max")
            
    return df

if __name__ == "__main__":
    FILE_PDF = "EDAN_2025_RESULTAT_NATIONAL_DETAILS.pdf"
    try:
        df_final = process_election_pdf(FILE_PDF)

        con = duckdb.connect("elections.db")
        con.execute("CREATE OR REPLACE TABLE resultats AS SELECT * FROM df_final")
        print(f"\n✅ Terminé : {len(df_final)} lignes dans 'elections.db'.")
    except Exception as e:
        print(f"❌ Erreur : {e}")