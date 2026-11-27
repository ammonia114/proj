ALTER TABLE found_items ADD COLUMN longitude REAL;
ALTER TABLE found_items ADD COLUMN latitude REAL CHECK (
    (longitude IS NULL AND latitude IS NULL) OR
    (longitude IS NOT NULL AND latitude IS NOT NULL AND longitude BETWEEN -180 AND 180 AND latitude BETWEEN -90 AND 90)
);

ALTER TABLE lost_items ADD COLUMN longitude REAL;
ALTER TABLE lost_items ADD COLUMN latitude REAL CHECK (
    (longitude IS NULL AND latitude IS NULL) OR
    (longitude IS NOT NULL AND latitude IS NOT NULL AND longitude BETWEEN -180 AND 180 AND latitude BETWEEN -90 AND 90)
);

ALTER TABLE claims ADD COLUMN longitude REAL;
ALTER TABLE claims ADD COLUMN latitude REAL CHECK (
    (longitude IS NULL AND latitude IS NULL) OR
    (longitude IS NOT NULL AND latitude IS NOT NULL AND longitude BETWEEN -180 AND 180 AND latitude BETWEEN -90 AND 90)
);
