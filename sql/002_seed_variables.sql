
INSERT INTO weather_variables (variable_id, source_key, unit)
VALUES
    (1, 'temperature_2m', convert_from(decode('c2b043', 'hex'), 'UTF8')),
    (2, 'relative_humidity_2m', '%'),
    (3, 'apparent_temperature', convert_from(decode('c2b043', 'hex'), 'UTF8'))
ON CONFLICT (variable_id)
DO UPDATE SET
    source_key = EXCLUDED.source_key,
    unit = EXCLUDED.unit;
