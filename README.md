# Monitorer une application Flask avec Prometheus et Grafana sur Minikube (WSL Ubuntu)
 
*Par Baye Lahad — SysAdmin & Junior DevSecOps | Cloud | Développeur Fullstack*
 
Dans ce projet, on déploie une application **Flask** dans un cluster **Minikube** tournant sous **WSL2 (Ubuntu)**, puis on la surveille avec **Prometheus** et **Grafana** installés par **Helm** (chart `kube-prometheus-stack`).
 
À la fin, tu auras :
 
- une application Flask qui expose ses propres métriques (`/metrics`) ;
- Prometheus qui collecte ces métriques et celles du cluster ;
- un dashboard Grafana complet (18 panneaux) importé en un clic ;
- des règles d'alerte (optionnel).
 
## Sommaire
 
1. [Architecture](#1-architecture)
2. [Prérequis](#2-prérequis)
3. [Structure du projet](#3-structure-du-projet)
4. [Étape 0 : préparer WSL](#étape-0--préparer-wsl)
5. [Étape 1 : Docker dans WSL](#étape-1--docker-dans-wsl)
6. [Étape 2 : installer kubectl, Minikube et Helm](#étape-2--installer-kubectl-minikube-et-helm)
7. [Étape 3 : démarrer le cluster](#étape-3--démarrer-le-cluster)
8. [Étape 4 : l'application Flask](#étape-4--lapplication-flask)
9. [Étape 5 : déployer sur Kubernetes](#étape-5--déployer-sur-kubernetes)
10. [Étape 6 : installer Prometheus et Grafana](#étape-6--installer-prometheus-et-grafana)
11. [Étape 7 : accéder à Grafana et Prometheus](#étape-7--accéder-à-grafana-et-prometheus)
12. [Étape 8 : brancher Prometheus sur Flask (ServiceMonitor)](#étape-8--brancher-prometheus-sur-flask-servicemonitor)
13. [Étape 9 : générer du trafic](#étape-9--générer-du-trafic)
14. [Étape 10 : visualiser dans Grafana](#étape-10--visualiser-dans-grafana)
15. [Étape 11 : alertes (optionnel)](#étape-11--alertes-optionnel)
16. [Mettre à jour l'application](#mettre-à-jour-lapplication)
17. [Métriques essentielles](#métriques-essentielles)
18. [Dépannage](#dépannage)
19. [Nettoyage](#nettoyage)
20. [Notes et corrections importantes](#notes-et-corrections-importantes)
 
## 1. Architecture
 
```text
Windows
└── WSL2 (Ubuntu)
    ├── Docker
    └── Minikube (driver docker)
        ├── namespace default
        │   ├── Deployment flask-app (2 pods, /metrics sur le port 5000)
        │   └── Service flask-service (port nommé "http")
        └── namespace monitoring
            ├── Prometheus  ──(ServiceMonitor)──> scrape flask-service:/metrics
            ├── Grafana     ──(datasource)──────> Prometheus
            └── node-exporter, kube-state-metrics, Alertmanager
```
 
Le navigateur Windows accède aux services par `localhost`, grâce à `kubectl port-forward` : **pas besoin de NodePort, de socat ni d'EC2**.
 
## 2. Prérequis
 
- Windows 10/11 avec **WSL2** et une distribution **Ubuntu**
- **8 Go de RAM** alloués à WSL (4 Go minimum pour Minikube)
- Connexion Internet pour télécharger les images et les charts Helm
 
## 3. Structure du projet
 
```text
flask-monitoring/
├── app.py
├── requirements.txt
├── Dockerfile
├── .dockerignore
├── k8s/
│   ├── flask-k8s.yaml
│   ├── flask-servicemonitor.yaml
│   └── flask-alerts.yaml
├── grafana/
│   └── dashboard-flask-kubernetes.json
└── scripts/
    ├── start-ports.sh
    └── load.sh
```
 
## Étape 0 : préparer WSL
 
La stack kube-prometheus-stack est gourmande. Dans Windows, crée ou édite `C:\Users\TON_NOM\.wslconfig` :
 
```ini
[wsl2]
memory=8GB
processors=4
```
 
Puis, dans PowerShell :
 
```powershell
wsl --shutdown
```
 
Relance Ubuntu et vérifie :
 
```bash
free -h
```
 
✅ **Contrôle** : `wsl --version` fonctionne et ta distribution tourne bien en WSL **2**.
 
## Étape 1 : Docker dans WSL
 
**Option A (la plus simple)** : Docker Desktop, avec *Settings → Resources → WSL integration* activé pour Ubuntu.
 
**Option B** : Docker Engine directement dans Ubuntu :
 
```bash
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER
```
 
Ferme puis rouvre le terminal Ubuntu.
 
✅ **Contrôle** :
 
```bash
docker run hello-world
```
 
Le message « Hello from Docker! » doit s'afficher.
 
## Étape 2 : installer kubectl, Minikube et Helm
 
```bash
sudo apt update && sudo apt install -y curl conntrack
 
# Minikube
curl -LO https://github.com/kubernetes/minikube/releases/latest/download/minikube-linux-amd64
sudo install minikube-linux-amd64 /usr/local/bin/minikube && rm minikube-linux-amd64
 
# kubectl
curl -LO "https://dl.k8s.io/release/$(curl -L -s https://dl.k8s.io/release/stable.txt)/bin/linux/amd64/kubectl"
sudo install kubectl /usr/local/bin/kubectl && rm kubectl
 
# Helm
curl https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash
```
 
✅ **Contrôle** :
 
```bash
minikube version
kubectl version --client
helm version
```
 
## Étape 3 : démarrer le cluster
 
```bash
minikube start --driver=docker --cpus=2 --memory=4096
kubectl get nodes
```
 
✅ **Contrôle** : le nœud `minikube` est en `Ready`.
 
## Étape 4 : l'application Flask
 
Crée le dossier du projet :
 
```bash
mkdir -p ~/flask-monitoring/{k8s,grafana,scripts}
cd ~/flask-monitoring
```
 
### `app.py`
 
Les métriques sont servies sur `/metrics`, **sur le même port que l'application** (5000). C'est plus simple pour Kubernetes qu'un second port.
 
```python
from flask import Flask, Response, request
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
 
app = Flask(__name__)
 
REQUESTS = Counter("flask_request_count", "Nombre de requêtes", ["method", "endpoint"])
LATENCY = Histogram("flask_request_duration_seconds", "Durée des requêtes", ["endpoint"])
 
 
@app.route("/")
def hello():
    with LATENCY.labels("/").time():
        REQUESTS.labels(request.method, "/").inc()
        return "Hello, Flask!"
 
 
@app.route("/metrics")
def metrics():
    return Response(generate_latest(), mimetype=CONTENT_TYPE_LATEST)
 
 
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
```
 
### `requirements.txt`
 
```text
flask
prometheus_client
```
 
### `Dockerfile`
 
```dockerfile
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py .
EXPOSE 5000
CMD ["python", "app.py"]
```
 
### `.dockerignore`
 
```text
__pycache__/
*.pyc
.git/
k8s/
grafana/
scripts/
README.md
```
 
### Construire l'image directement dans Minikube
 
On construit l'image **dans le Docker de Minikube** : pas besoin de Docker Hub.
 
```bash
eval $(minikube docker-env)
docker build -t flask-app:1.0 .
```
 
`eval $(minikube docker-env)` ne vaut que pour le terminal en cours. Pour revenir à ton Docker normal :
 
```bash
eval $(minikube docker-env -u)
```
 
✅ **Contrôle** :
 
```bash
docker images | grep flask-app
```
 
## Étape 5 : déployer sur Kubernetes
 
### `k8s/flask-k8s.yaml`
 
```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: flask-app
spec:
  replicas: 2
  selector:
    matchLabels:
      app: flask-app
  template:
    metadata:
      labels:
        app: flask-app
    spec:
      containers:
      - name: flask-app
        image: flask-app:1.0
        imagePullPolicy: Never
        ports:
        - containerPort: 5000
---
apiVersion: v1
kind: Service
metadata:
  name: flask-service
  labels:
    app: flask-app
spec:
  selector:
    app: flask-app
  ports:
  - name: http
    port: 5000
    targetPort: 5000
```
 
Points importants :
 
- `imagePullPolicy: Never` : l'image existe seulement dans Minikube, Kubernetes ne doit pas essayer de la télécharger.
- Le port est **nommé** `http` et le Service porte le label `app: flask-app` : le ServiceMonitor en aura besoin à l'étape 8.
 
```bash
kubectl apply -f k8s/flask-k8s.yaml
kubectl get pods
```
 
Teste l'application (laisse la commande tourner dans un terminal) :
 
```bash
kubectl port-forward svc/flask-service 5000:5000
```
 
Ouvre `http://localhost:5000` puis `http://localhost:5000/metrics`.
 
✅ **Contrôle** : 2 pods en `Running`, « Hello, Flask! » s'affiche, et `/metrics` liste des lignes comme `flask_request_count_total`.
 
> **Si `/metrics` répond « Not Found »** : l'image contient l'ancienne version du code. Mets à jour `app.py`, reconstruis avec un **nouveau tag** et redéploie (voir [Mettre à jour l'application](#mettre-à-jour-lapplication)), puis relance le `port-forward`.
 
## Étape 6 : installer Prometheus et Grafana
 
```bash
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo update
helm install monitoring prometheus-community/kube-prometheus-stack \
  -n monitoring --create-namespace
kubectl get pods -n monitoring -w
```
 
Compte plusieurs minutes. Quitte le suivi avec `Ctrl+C` quand tout est en `Running`.
 
✅ **Contrôle** : tous les pods du namespace `monitoring` sont `Running` (ou `Completed`).
 
## Étape 7 : accéder à Grafana et Prometheus
 
### Mot de passe de Grafana
 
L'utilisateur est `admin`. Récupère le mot de passe :
 
```bash
kubectl get secret -n monitoring monitoring-grafana \
  -o jsonpath="{.data.admin-password}" | base64 -d; echo
```
 
### Ouvrir les ports
 
Le plus simple, avec le script fourni :
 
### `scripts/start-ports.sh`
 
```bash
#!/usr/bin/env bash
# Ouvre les 3 port-forwards : Flask (5000), Grafana (3000), Prometheus (9090)
trap 'kill 0' EXIT
kubectl port-forward svc/flask-service 5000:5000 &
kubectl port-forward -n monitoring svc/monitoring-grafana 3000:80 &
kubectl port-forward -n monitoring svc/monitoring-kube-prometheus-prometheus 9090:9090 &
echo "Flask :      http://localhost:5000"
echo "Grafana :    http://localhost:3000"
echo "Prometheus : http://localhost:9090"
wait
```
 
```bash
chmod +x scripts/*.sh
./scripts/start-ports.sh
```
 
Laisse ce terminal ouvert. Les trois services sont maintenant accessibles depuis ton navigateur Windows :
 
| Service | URL |
|---|---|
| Flask | http://localhost:5000 |
| Grafana | http://localhost:3000 |
| Prometheus | http://localhost:9090 |
 
✅ **Contrôle** : tu te connectes à Grafana, et dans Prometheus, *Status → Targets* affiche des cibles `UP`.
 
## Étape 8 : brancher Prometheus sur Flask (ServiceMonitor)
 
Sans cette étape, Prometheus ne sait pas qu'il doit collecter les métriques de Flask.
 
### `k8s/flask-servicemonitor.yaml`
 
```yaml
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata:
  name: flask-monitor
  labels:
    release: monitoring
spec:
  namespaceSelector:
    matchNames: ["default"]
  selector:
    matchLabels:
      app: flask-app
  endpoints:
  - port: http
    path: /metrics
    interval: 15s
```
 
```bash
kubectl apply -f k8s/flask-servicemonitor.yaml
kubectl get servicemonitor
```
 
Le label `release: monitoring` est **obligatoire** : c'est lui que la stack Helm utilise pour retrouver les ServiceMonitor.
 
Attends environ 1 minute, puis dans Prometheus (`http://localhost:9090`), ouvre *Status → Targets* : une cible `flask-monitor` doit apparaître en `UP` (2 pods).
 
✅ **Contrôle** : dans Prometheus, la requête suivante retourne des valeurs `1` :
 
```text
up{service="flask-service"}
```
 
## Étape 9 : générer du trafic
 
### `scripts/load.sh`
 
```bash
#!/usr/bin/env bash
# Génère du trafic vers Flask (port-forward 5000 actif). Usage : ./scripts/load.sh [nombre]
N=${1:-1000}
for i in $(seq 1 "$N"); do
  curl -s localhost:5000/ > /dev/null
  sleep 0.1
done
echo "Terminé : $N requêtes envoyées."
```
 
```bash
./scripts/load.sh 1000
```
 
## Étape 10 : visualiser dans Grafana
 
### Option A : importer le dashboard prêt à l'emploi (recommandé)
 
Le fichier `grafana/dashboard-flask-kubernetes.json` contient **18 panneaux**.
 
1. Dans Grafana : **Dashboards → New → Import**.
2. Clique sur **Upload dashboard JSON file** et choisis `dashboard-flask-kubernetes.json`.
3. Dans la liste **Prometheus**, sélectionne ta source de données Prometheus.
4. Clique sur **Import**.
 
Le dashboard se règle sur les 15 dernières minutes et se rafraîchit toutes les 10 secondes.
 
| Section | Panneaux |
|---|---|
| **Application Flask** | Requêtes totales, requêtes par seconde, latence p95, pods actifs, requêtes par pod, latence p50/p95/p99 |
| **Pods Flask (ressources)** | CPU, mémoire, trafic réseau, redémarrages, état des pods |
| **Cluster / nœud** | Jauges CPU, mémoire et disque du nœud, pods par namespace |
 
> **Source de données** : la stack Helm crée automatiquement une source **Prometheus** dans Grafana (*Connections → Data sources*). N'en crée pas une deuxième. Si tu dois le faire à la main, l'URL est :
> `http://monitoring-kube-prometheus-prometheus.monitoring.svc.cluster.local:9090`
> (et surtout pas `http://localhost:9090`, car Grafana tourne dans un pod).
 
### Option B : créer un panneau à la main
 
1. **Dashboards → New → New dashboard → Add visualization**, source **Prometheus**.
2. Dans la zone de requête, passe de *Builder* à **Code**.
3. Colle une requête, clique sur **Run queries**, mets la plage sur *Last 15 minutes*.
 
Requêtes utiles :
 
| Titre | Requête PromQL | Visualisation |
|---|---|---|
| Requêtes par seconde | `sum(rate(flask_request_count_total[1m]))` | Time series |
| Total de requêtes | `sum(flask_request_count_total)` | Stat |
| Latence p95 | `histogram_quantile(0.95, sum(rate(flask_request_duration_seconds_bucket[5m])) by (le))` | Time series (unité : seconds) |
| Pods Flask actifs | `count(up{service="flask-service"} == 1)` | Stat |
| CPU par pod | `sum(rate(container_cpu_usage_seconds_total{namespace="default",pod=~"flask-app.*",container!=""}[2m])) by (pod)` | Time series |
| Mémoire par pod | `sum(container_memory_working_set_bytes{namespace="default",pod=~"flask-app.*",container!=""}) by (pod)` | Time series (unité : bytes) |
 
### Dashboards Kubernetes intégrés
 
La stack installe déjà des dashboards prêts à l'emploi. Dans *Dashboards*, ouvre par exemple **Kubernetes / Compute Resources / Namespace (Pods)** puis sélectionne le namespace `default` pour voir CPU et mémoire de tes pods Flask.
 
### Le dashboard Grafana 3662
 
L'ID 3662 correspond à **« Prometheus 2.0 Overview »**, qui surveille **Prometheus lui-même** (pas le cluster Kubernetes). Tu peux l'importer pour voir la santé de Prometheus : *Dashboards → New → Import → 3662*.
 
## Étape 11 : alertes (optionnel)
 
### `k8s/flask-alerts.yaml`
 
```yaml
apiVersion: monitoring.coreos.com/v1
kind: PrometheusRule
metadata:
  name: flask-alerts
  labels:
    release: monitoring
spec:
  groups:
  - name: flask.rules
    rules:
    - alert: FlaskTargetDown
      expr: up{service="flask-service"} == 0
      for: 1m
      labels:
        severity: critical
      annotations:
        summary: "Un pod Flask n'est plus scrapé par Prometheus"
    - alert: FlaskHighLatency
      expr: histogram_quantile(0.95, sum(rate(flask_request_duration_seconds_bucket[5m])) by (le)) > 0.5
      for: 5m
      labels:
        severity: warning
      annotations:
        summary: "Latence p95 de Flask supérieure à 500 ms"
```
 
```bash
kubectl apply -f k8s/flask-alerts.yaml
```
 
Vérifie dans Prometheus : *Alerts*. Pour tester `FlaskTargetDown`, supprime le Deployment :
 
```bash
kubectl scale deployment flask-app --replicas=0
```
 
Remets-le ensuite avec `--replicas=2`.
 
## Mettre à jour l'application
 
Utilise toujours un **nouveau tag** : avec `imagePullPolicy: Never`, réutiliser `1.0` fait garder l'ancienne image aux pods.
 
```bash
eval $(minikube docker-env)
docker build -t flask-app:1.1 .
kubectl set image deployment/flask-app flask-app=flask-app:1.1
kubectl rollout status deployment/flask-app
```
 
Pense à mettre aussi `image: flask-app:1.1` dans `k8s/flask-k8s.yaml`, puis relance le `port-forward` Flask (l'ancien est attaché aux anciens pods).
 
## Métriques essentielles
 
| Catégorie | Métrique | Description |
|---|---|---|
| CPU | `container_cpu_usage_seconds_total` | Utilisation CPU des conteneurs |
| Mémoire | `container_memory_working_set_bytes` | Mémoire réellement utilisée |
| Réseau | `container_network_receive_bytes_total`, `container_network_transmit_bytes_total` | Trafic réseau |
| Pod | `kube_pod_status_phase` | État du pod |
| Redémarrages | `kube_pod_container_status_restarts_total` | Redémarrages des conteneurs |
| Nœud | `node_cpu_seconds_total`, `node_memory_MemAvailable_bytes` | Ressources du nœud |
| Cible | `up` | Cible joignable (1) ou non (0) |
| Flask | `flask_request_count_total` | Nombre de requêtes (la lib ajoute `_total` aux compteurs) |
| Flask | `flask_request_duration_seconds_bucket` | Histogramme de latence |
 
## Dépannage
 
| Problème | Cause probable | Solution |
|---|---|---|
| `/metrics` répond « Not Found » | Ancienne image dans les pods | Reconstruire avec un nouveau tag et `kubectl set image` |
| `ImagePullBackOff` sur Flask | Image construite hors de Minikube | `eval $(minikube docker-env)` puis rebuild, garder `imagePullPolicy: Never` |
| Pods Prometheus en `Pending` | Pas assez de RAM | Augmenter `memory` dans `.wslconfig`, `wsl --shutdown`, `minikube start --memory=...` |
| Cible Flask absente dans Targets | ServiceMonitor mal configuré | Vérifier le label `release: monitoring`, le port nommé `http` et le label `app: flask-app` du Service |
| « Please enter a valid URL » dans Grafana | Champ vide lors de l'ajout d'une source | Ne pas créer de source : utiliser celle existante (Prometheus) |
| Grafana ne joint pas Prometheus | URL en `localhost` | Utiliser l'URL interne du service (voir étape 10) |
| `port-forward` coupé | Pod redémarré ou terminal fermé | Relancer `./scripts/start-ports.sh` |
| Panneaux « No data » | Pas de trafic ou métrique absente | Lancer `./scripts/load.sh`, tester la requête dans *Explore* |
| Métriques du nœud absentes | Limites du driver Docker de Minikube | Utiliser les dashboards Kubernetes intégrés |
 
Réflexe de debug : `kubectl get pods -A`, puis `kubectl logs <pod>`, puis `kubectl describe pod <pod>`.
 
## Nettoyage
 
```bash
kubectl delete -f k8s/
helm uninstall monitoring -n monitoring
kubectl delete namespace monitoring
minikube stop          # ou : minikube delete (supprime tout le cluster)
```
 
## Notes et corrections importantes
 
Par rapport à un tuto classique sur EC2, ce projet est adapté à WSL et corrige plusieurs points :
 
- **Pas de `socat` ni de NodePort** : `kubectl port-forward` suffit sous WSL2.
- **Métriques Flask** : exposées sur `/metrics` (port 5000), au lieu d'un port 8000 que le Service n'exposait pas.
- **ServiceMonitor obligatoire** : sans lui, Prometheus ne collecte pas l'application.
- **Nom de métrique** : `flask_request_count_total` (suffixe `_total` ajouté par la bibliothèque), pas `flask_request_count`.
- **Dashboard 3662** : c'est « Prometheus 2.0 Overview », pas un dashboard Kubernetes.
- **Namespace dédié** `monitoring` : les commandes `kubectl` pour Grafana et Prometheus utilisent `-n monitoring`.
 
Bon monitoring ! 🚀
 