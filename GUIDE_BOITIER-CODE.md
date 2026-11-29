# Guide rapide — BOITIER-CODE (Windows 10)

Bienvenue dans **BOITIER-CODE**, votre application française de création et de modification de projets sans ligne de commande, au design inspiré de **Visual Studio Code**.

---

## 1. Démarrer l'application sur votre PC Windows 10 (2 modes au choix en parallèle !)

Vous disposez des **2 modes d'ouverture en parallèle** dans le même dossier (sans occuper d'espace disque en double, et en partageant vos mêmes clés d'IA, réglages et projets) :

- **Option A — Fenêtre logicielle indépendante *(comme Visual Studio Code)* :**
  - Double-cliquez sur **`Lancer_BOITIER-CODE.bat`** *(ou créez l'icône sur votre Bureau Windows en lançant une fois **`Creer_Raccourci_Bureau.bat`**)*.
  - **BOITIER-CODE** s'ouvre dans **sa propre fenêtre dédiée** (sans barre d'adresse ni onglets Internet, avec son logo dans la barre des tâches).
- **Option B — Onglet dans votre navigateur habituel :**
  - Double-cliquez sur **`Lancer_BOITIER-CODE_Navigateur.bat`**.
  - **BOITIER-CODE** s'ouvre directement dans un onglet classique de votre navigateur Internet.
- *Astuce : la toute première fois uniquement, patientez 1 à 2 minutes le temps de l'installation automatique des composants.*

---

## 2. Choisir votre thème (VS Code ou BOITIER-CODE) et vos clés d'IA

1. Cliquez sur **Réglages** (en haut à droite ou via l'icône d'engrenage en bas à gauche).
2. Choisissez votre **Apparence visuelle** parmi **4 thèmes** et votre **police d'écriture** (*Style VS Code — Segoe UI* activée par défaut) :
   - **VS Code Sombre — Dark Modern** *(activé par défaut)*
   - **VS Code Clair — Light Modern**
   - **BOITIER-CODE Clair**
   - **BOITIER-CODE Sombre**
3. Collez une ou plusieurs clés parmi vos **7 services d'IA intégrés** :
   - **1. Groq** (`gsk_...`)
   - **2. Google Gemini** (`AIza...`)
   - **3. ModelScope** (`ms-...`)
   - **4. Cloudflare Workers AI** (Clé + *Account ID*)
   - **5. OpenRouter** (`sk-or-...`)
   - **6. NVIDIA AI** (`nvapi-...`)
   - **7. Mistral AI** (Clé gratuite *Mistral Studio Experiment* pour Devstral / Codestral / Nemo, et/ou Clé dédiée gratuite *Codestral*)
4. Cliquez sur **Enregistrer** (vos clés restent uniquement sur votre ordinateur et ne sont jamais envoyées sur GitHub).
   - *Astuce : le **relais automatique** bascule tout seul vers une autre IA configurée si l'une d'elles est momentanément saturée.*

---

## 3. Les 2 modes de travail et les repères visuels

- **Construire / Modifier *(Bleu)* :** l'IA crée ou modifie directement les fichiers cochés dans l'explorateur par dossiers à gauche, sauvegarde chaque étape, et réfléchit automatiquement en profondeur sur les gros chantiers.
- **Discuter / Question *(Vert émeraude)* :** vous discutez librement et demandez conseil en français avec la garantie à 100 % qu'aucun fichier ne sera modifié.
- **Barre verticale à l'extrême gauche :** un clic sur la première icône déplie ou replie la colonne des fichiers pour agrandir votre espace.
- **Fine barre d'état tout en bas :** purement informative, elle indique en un coup d'œil la branche GitHub, le projet actif, le nombre de fichiers cochés, l'état de l'IA (*Prêt* / *Réflexion en cours*) et le thème actif.

---

## 4. Aperçu Ordinateur / Android / iPhone et synchronisation GitHub

- **Bouton `Aperçu` :** affiche en direct le rendu visuel de votre application à droite de la discussion, avec **3 formats d'écran au choix** :
  - **Ordinateur** *(plein écran)*
  - **Android** *(simulation d'écran Android 360 × 740, pivotable)*
  - **iPhone** *(simulation d'écran iPhone 390 × 780, pivotable)*
- **Bouton `GitHub` :**
  - **Envoyer sur GitHub :** sauvegarde et met en ligne votre travail sur votre compte GitHub en 1 clic.
  - **Récupérer depuis GitHub :** met à jour votre ordinateur avec la dernière version en ligne.
  - **Créer ou ouvrir un projet :** démarrez un nouveau projet vierge ou ouvrez n'importe lequel de vos dépôts GitHub existants.
