# Migracion de telemetria batch

Desde la raiz del repositorio, con las dependencias de backend instaladas y
`DATABASE_URL` apuntando a la base existente del prototipo:

```sh
alembic -c backend/alembic.ini upgrade head
```

Esta primera revision parte del esquema anterior que ya incluye
`lecturas.id_nodo`, `sequence`, `measured_at` y `status`. Conserva las filas
existentes con `sample_id=NULL`, sin borrar tablas ni datos. Debe ejecutarse
antes de arrancar el backend actualizado. Las credenciales antiguas de dispositivo
requieren reprovisionamiento con el formato `<device_id>.<secret>`.

En una base completamente nueva, el arranque temporal con `create_all()` crea
el esquema final. Solo en ese caso, registrar la revision ya aplicada con:

```sh
alembic -c backend/alembic.ini stamp head
```

No usar `stamp` para saltear la migracion de una base existente. El downgrade se
rechaza porque reducir sequences a INTEGER o eliminar samples perderia datos.

Tests desde la raiz: `python -m pytest backend/tests`. Los tests usan SQLite
transitorio con IDs asignados en el fixture para reproducir los IDs generados
por PostgreSQL; no ejecutan migraciones sobre una base de produccion.
