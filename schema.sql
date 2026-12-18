CREATE TABLE production (
    observed_at TIMESTAMP NOT NULL,
    plant_code VARCHAR(16) NOT NULL,
    array_no INTEGER NOT NULL,
    energy_kwh REAL NOT NULL CHECK (energy_kwh >= 0),
    PRIMARY KEY (plant_code, observed_at, array_no)
);
CREATE TABLE weather (
    measured_at TIMESTAMP NOT NULL,
    plant_code VARCHAR(16) NOT NULL,
    irradiance_wm2 REAL NOT NULL,
    air_temp_c REAL NOT NULL,
    PRIMARY KEY (plant_code, measured_at)
);
CREATE TABLE gateway (
    received_at TIMESTAMP NOT NULL,
    plant_code VARCHAR(16) NOT NULL,
    expected_packets INTEGER NOT NULL,
    accepted_packets INTEGER NOT NULL,
    rejected_packets INTEGER NOT NULL,
    parser_build INTEGER NOT NULL,
    PRIMARY KEY (received_at, plant_code)
);
CREATE TABLE dispatch (
    effective_at TIMESTAMP NOT NULL,
    plant_code VARCHAR(16) NOT NULL,
    export_limit_pct REAL NOT NULL,
    PRIMARY KEY (plant_code, effective_at)
);
CREATE TABLE rollout (
    deployed_at TIMESTAMP NOT NULL,
    plant_code VARCHAR(16) NOT NULL,
    parser_build INTEGER NOT NULL,
    PRIMARY KEY (plant_code, deployed_at)
);
