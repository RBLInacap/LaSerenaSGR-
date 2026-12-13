# Pruebas de seguridad y de carga (Evaluación 4 – Ingeniería de Software)

Complementan las pruebas automatizadas de `backend/` (`python manage.py test sgr_app`).
Se ejecutan contra un servidor en marcha, nunca contra datos reales.

## Pruebas de seguridad (OWASP Top 10)

Requisitos del ambiente: los usuarios de prueba `admin`, `coordinador`, `delegado_centro`,
`delegado_norte`, `funcionario_centro`, `funcionario_norte` y `consulta` con la clave
`Prueba.Segura.2026!`; los roles privilegiados con el secreto TOTP de prueba indicado en el
script; un período abierto en curso y el ítem de medición con id 54 para el cargo Gestor Territorial.

```bash
pip install requests pillow
python pruebas/seguridad_owasp.py http://127.0.0.1:8000 resultados_seguridad.json
```

## Prueba de carga (RNF-001 / RNF-002)

```bash
pip install locust
locust -f pruebas/carga_locust.py --headless -u 50 -r 5 -t 2m --host http://127.0.0.1:8000
```
