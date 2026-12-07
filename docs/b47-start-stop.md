# Start/Stop y fechas de gestión eléctrica por ENET

Con el coche estacionado, freno puesto, contacto dado y motor parado, usar
`./g30-battery --start-stop`. Esta consulta independiente usa únicamente
ReadDataByIdentifier (0x22) en la DDE (0x12). Comprueba el índice SGBD mediante
F150 antes de consultar los registros de la variante reconocida. Si la DDE no
contesta se guarda el resultado y se detiene la consulta. El diagnóstico no
requiere el VIN. Revisar el JSON antes de compartirlo en privado.

| Registro | Interpretación |
|---|---|
| 58B4 y 58B5 | Palabras de estado MSA del conductor y del sistema en el instante de lectura. Se muestran los cuatro bytes tal como llegan. Falta un mapa de bits verificado para identificar cada causa actual. |
| 4092 | Historial de inhibiciones eléctricas: carga baja, tensión de arranque baja, temperatura alta y consumo elevado (bytes 42–45). En la disposición extendida se añade temperatura baja (byte 53). 255 se muestra como desconocido. Un contador positivo documenta antecedentes. |
| 401D | Hasta cuatro eventos de reducción de consumidores eléctricos. El registro da día y mes, sin año. Se descartan fechas imposibles y ranuras vacías. |
| 40AA | En D83BX7C0, número de cambios registrados, kilometraje del último y contador interno del día del cambio. La referencia de calendario del contador está sin verificar. Cero cambios registrados también puede corresponder a una batería sustituida sin registrar. |

Los catálogos describen además el resultado de días desde el cambio en STATUS_BZEDIAG (403B). Falta confirmar su posición en la respuesta del vehículo. Por esa razón el lector no estima una fecha de sustitución a partir de ese registro. No se ha identificado una fecha de fabricación de la batería de 12 V en los campos revisados. La lectura no registra ni programa una batería.

Fuentes de las definiciones y del reconocimiento de variantes:

- [D83BX7C0, STATUS_MSAINFO2](https://github.com/emdzej/ediabasx-docs-sgbd/blob/b644de8fbfbb4b207f57794e3c7894dc1dc58627/docs/sgbd/D83BX7C0.md#job-status-msainfo2)
- [D70BX7A0](https://github.com/emdzej/ediabasx-docs-sgbd/blob/b644de8fbfbb4b207f57794e3c7894dc1dc58627/docs/sgbd/d70bx7a0.md)
- [D75BX7A0](https://github.com/emdzej/ediabasx-docs-sgbd/blob/b644de8fbfbb4b207f57794e3c7894dc1dc58627/docs/sgbd/d75bx7a0.md)
- [Índices SGBD](https://github.com/alexp50/bmw-apps/blob/7302c222e5a5767cbc55d743803ba09e4aac20b6/apps/dpf_monitor/catalog.js)

En r4, el lector envía primero una consulta de presencia (3E 00) a 0x12.
El JSON conserva la respuesta positiva, negativa con su NRC, el timeout o
el error de transporte en `start_stop.presence`. Luego lee F150 en la misma
conexión, salvo si esta se ha perdido. Un acuse de la pasarela HSFZ por sí
solo no cuenta como respuesta de la centralita.
