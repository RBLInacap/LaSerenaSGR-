"""Prueba de carga del SGR (disponibilidad, RNF-001/RNF-002).

Simula funcionarios que consultan su panel y la API, y un monitoreo de salud.
Uso: locust -f carga_locust.py --headless -u 50 -r 5 -t 2m --host http://127.0.0.1:8000
"""
import requests
from locust import HttpUser, between, events, task

TOKEN = {}


@events.test_start.add_listener
def obtener_token(environment, **_):
    r = requests.post(f'{environment.host}/api/v1/auth/token/',
                      json={'username': 'funcionario_centro', 'password': 'Prueba.Segura.2026!'}, timeout=10)
    TOKEN['access'] = r.json()['access']


class Funcionario(HttpUser):
    wait_time = between(1, 3)

    def on_start(self):
        self.h = {'Authorization': f"Bearer {TOKEN['access']}"}

    @task(4)
    def listar_actividades(self):
        self.client.get('/api/v1/actividades/', headers=self.h, name='GET /api/v1/actividades/')

    @task(2)
    def mi_ficha(self):
        self.client.get('/api/v1/usuarios/', headers=self.h, name='GET /api/v1/usuarios/')

    @task(2)
    def periodos(self):
        self.client.get('/api/v1/periodos/', headers=self.h, name='GET /api/v1/periodos/')

    @task(1)
    def login_page(self):
        self.client.get('/login/', name='GET /login/')

    @task(1)
    def salud(self):
        self.client.get('/health/?profundo=1', name='GET /health/?profundo=1')
