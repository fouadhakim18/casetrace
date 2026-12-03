# Démarrage rapide (Windows)

1. Double-cliquer sur `setup.cmd` : installe les dépendances et génère le benchmark (200 dossiers fictifs).
2. Copier `.env.example` en `.env` et renseigner une clé (Groq, Mistral, Gemini) ou un serveur Ollama local.
3. Double-cliquer sur `start.cmd`, puis ouvrir http://127.0.0.1:8768.
4. Cliquer sur « Load sample dossiers », choisir un dossier, une méthode, puis « Investigate ».
   Cliquer sur un passage cité pour le voir surligné sur la page du PDF.

Évaluation :

- `run_smoke.cmd` : petit essai réel sur les 8 dossiers d'exemple (environ 30 appels au modèle).
- `run_benchmark.cmd` : benchmark complet sur les 160 dossiers de test (environ 1 600 appels). On peut l'arrêter et
  le relancer : les dossiers déjà traités sont ignorés et les réponses sont mises en cache.
- Les résultats sont écrits dans `docs/RESULTS.md` et visibles dans l'onglet « Benchmark ».

Sans clé, la méthode « Rules only » fonctionne quand même.
