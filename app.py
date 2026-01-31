import streamlit as st
import duckdb
import os
import re
import pandas as pd
import plotly.express as px
from groq import Groq
from dotenv import load_dotenv

# --- CONFIGURATION & ENVIRONNEMENT ---
load_dotenv()
st.set_page_config(page_title="Assistant Électoral CI 2025", layout="wide", page_icon="🗳️")

# --- SERVICES ---
@st.cache_resource
def init_services():
    # Connexion DuckDB
    con = duckdb.connect("elections.db", read_only=True)
    client = Groq(api_key=os.getenv("GROQ_API_SECRET"))
    return con, client

# --- LOGIQUE DE SÉCURITÉ ---
class SQLGuard:
    FORBIDDEN = ["DROP", "DELETE", "INSERT", "UPDATE", "ALTER", "TRUNCATE"]

    @staticmethod
    def validate_and_clean(query):
        # Nettoyage des balises Markdown LLM
        query = query.replace("```sql", "").replace("```", "").strip()
        q_upper = query.upper()
        
        # Protection contre les instructions malveillantes
        if not q_upper.startswith("SELECT"):
            return False, "Sécurité : Seules les requêtes de lecture (SELECT) sont autorisées."
        
        for word in SQLGuard.FORBIDDEN:
            if re.search(rf"\b{word}\b", q_upper):
                return False, f"Opération interdite détectée : {word}"
        
        # Gestion du LIMIT
        query = query.rstrip(" ;")
        if "LIMIT" not in q_upper:
            query += " LIMIT 100"
            
        return True, query

# --- MOTEUR RAG & ROUTEUR---
class RAGNarrator:
    @staticmethod
    def generate_sql(question, client):
        prompt = f"""Tu es un expert SQL spécialisé dans DuckDB. Ta tâche est de convertir des questions en langage naturel en requêtes SQL DuckDB valides et optimisées.

La base contient une table principale :

Table : resultats

Colonnes :
- region (VARCHAR)
- circ_code (VARCHAR)
- circonscription (VARCHAR)
- nb_bv (INTEGER)
- inscrits (INTEGER)
- votants (INTEGER)
- taux_participation (DECIMAL)
- bull_ets_nuls (INTEGER)
- suffrages_exprimes (INTEGER)
- nb_bulletins_blancs (INTEGER)
- taux_blancs (DECIMAL)
- parti (VARCHAR)
- candidat (VARCHAR)
- voix (INTEGER)
- taux_voix (DECIMAL)
- elu (VARCHAR) : 'OUI' ou 'NON'

Règles IMPORTANTES :
1. Tu dois générer UNIQUEMENT du SQL DuckDB, sans aucun texte explicatif.
2. Utilise ILIKE pour les filtres texte (region, circonscription, parti, candidat).
3. Pour les élus, filtre avec WHERE elu = 'OUI'.
4. Pour les classements, utilise ORDER BY ... DESC et LIMIT.
5. Ajoute TOUJOURS un LIMIT (<= 100) à la fin si ce n'est pas déjà le cas.
6. Si la question ne peut pas être répondue avec ces colonnes (ex: météo, président, etc.),
   tu dois répondre exactement : HORS_SUJET

Exemples :

Question: Combien de sièges le RHDP a-t-il remportés ?
        Question: {question}"""
        
        res = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
            temperature=0
        )
        return res.choices[0].message.content

    @staticmethod
    def synthesize(question, df, client):

        if df is None or df.empty:
            return "**Introuvable dans l'ensemble de données PDF fourni.** L'information n'existe pas dans les résultats officiels de 2025."

        context = df.head(10).to_string(index=False)
        prompt = f"Données : {context}\nQuestion : {question}\nRéponds de façon naturelle et précise."
        
        res = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3
        )
        return res.choices[0].message.content

# --- VISUALISATION (Charts) ---
class ChartWizard:
    @staticmethod
    def create(df, question):
        if df.empty or len(df.columns) < 2: return None
        
        # Extraction colonnes numériques et textuelles
        nums = df.select_dtypes(include=['number']).columns
        txts = df.select_dtypes(include=['object']).columns
        
        if not nums.any() or not txts.any(): return None

        # Choix intelligent du graphique
        question_lower = question.lower()
        
        # Logique de sélection du graphique

        if "part" in question_lower or "répartition" in question_lower:
            fig = px.pie(
                df, 
                names=txts[0], 
                values=nums[0], 
                title="Répartition des voix (Données PDF 2025)", 
                hole=0.4,
                color_discrete_sequence=px.colors.qualitative.Pastel
            )
        else:
            fig = px.bar(
                df, 
                x=txts[0], 
                y=nums[0], 
                title="Analyse comparative des résultats", 
                color=txts[0],
                labels={txts[0]: "Entité", nums[0]: "Nombre"},
                template="plotly_white"
            )
        # Optimisation visuelle pour l'interface Streamlit
        fig.update_layout(margin=dict(l=20, r=20, t=40, b=20))
        return fig
# --- INTERFACE PRINCIPALE ---
def main():
    st.markdown('<h1 style="color: #FF7A00;">🗳️ Assistant Électoral CI 2025</h1>', unsafe_allow_html=True)
    con, client = init_services()

    if "messages" not in st.session_state:
        st.session_state.messages = []

    # Sidebar avec questions d'acceptation
    with st.sidebar:
        st.header("Questions suggérées")
        for q in ["Combien de sièges le RHDP a-t-il remportés ?",
                  "Quels sont les résultats pour la région d'Abidjan ?",
                   "Les 10 candidats les mieux classés par score dans la région GBEKE.",
                  "Top 5 des candidats par voix obtenues",
                  "Taux de participation par région"]:
            if st.button(q): st.session_state.user_query = q

    # Gestion de l'input
    user_input = st.chat_input("Posez votre question...")
    if "user_query" in st.session_state:
        user_input = st.session_state.user_query
        del st.session_state.user_query

    if user_input:
        st.session_state.messages.append({"role": "user", "content": user_input})
        with st.chat_message("user"): st.write(user_input)

        with st.spinner("Analyse en cours..."):
            # 1. Pipeline SQL (Niveau 1)
            raw_sql = RAGNarrator.generate_sql(user_input, client)
            
            if "HORS_SUJET" in raw_sql:
                ans = "📍 Absent de l'ensemble de données. Je ne traite que les résultats électoraux."
                st.chat_message("assistant").write(ans)
                st.session_state.messages.append({"role": "assistant", "content": ans})
                return

            # 2. Sécurité & Validation
            is_safe, final_sql = SQLGuard.validate_and_clean(raw_sql)
            if not is_safe:
                st.error(final_sql)
                return

            # 3. Exécution & RAG
            try:
                df = con.execute(final_sql).df()
                answer = RAGNarrator.synthesize(user_input, df, client)
                chart = ChartWizard.create(df, user_input)

                with st.chat_message("assistant"):
                    st.markdown(answer)
                    if not df.empty:
                        st.dataframe(df)
                        if chart: st.plotly_chart(chart, use_container_width=True)
                
                st.session_state.messages.append({"role": "assistant", "content": answer, "df": df, "chart": chart})
            
            except Exception as e:
                st.error(f"Erreur lors de l'exécution : {e}")

if __name__ == "__main__":
    main()