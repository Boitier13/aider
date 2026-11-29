# Guide rapide — BOITIER-CODE (Windows 10)

Bienvenue dans **BOITIER-CODE**, votre espace de création et de modification d'applications en français, sans ligne de commande, au design inspiré de **Visual Studio Code**.

---

## 1. Démarrer l'application sur votre PC Windows 10

1. Ouvrez le dossier de **BOITIER-CODE** sur votre ordinateur.
2. Double-cliquez simplement sur le fichier **`Lancer_BOITIER-CODE.bat`**.
   - **La toute première fois :** une fenêtre prépare automatiquement les composants nécessaires (patientez 1 à 2 minutes).
   - **Toutes les fois suivantes :** l'application s'ouvre directement en **1 seconde** dans votre navigateur habituel.
3. Gardez la petite fenêtre noire ouverte en arrière-plan tant que vous travaillez.

---

## 2. Choisir votre thème (BOITIER-CODE ou VS Code) et vos clés d'IA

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

- **Construire / Modifier :** l'IA crée ou modifie directement les fichiers cochés dans l'explorateur par dossiers à gauche, sauvegarde chaque étape, et réfléchit automatiquement en profondeur sur les gros chantiers.
- **Discuter / Question :** vous discutez librement et demandez conseil en français avec la garantie à 100 % qu'aucun fichier ne sera modifié.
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
