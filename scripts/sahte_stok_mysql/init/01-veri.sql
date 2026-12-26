CREATE TABLE urun (
    kod VARCHAR(64) PRIMARY KEY, tur VARCHAR(64), cap_mm DECIMAL(10,3), boy_mm DECIMAL(10,3), malzeme VARCHAR(64), fiyat DECIMAL(12,4) NOT NULL, aktif BOOLEAN NOT NULL DEFAULT TRUE
) DEFAULT CHARSET=utf8mb4;
CREATE TABLE depo_stok (
    kod VARCHAR(64) NOT NULL, depo VARCHAR(64) NOT NULL, eldeki DECIMAL(14,3) NOT NULL, rezerve DECIMAL(14,3) NOT NULL DEFAULT 0, PRIMARY KEY (kod, depo),
    FOREIGN KEY (kod) REFERENCES urun (kod)
) DEFAULT CHARSET=utf8mb4;
INSERT INTO urun (kod, tur, cap_mm, boy_mm, malzeme, fiyat) VALUES ('V-0210', 'vida', 2.0, 10.0, 'çelik', 0.45);
INSERT INTO depo_stok VALUES ('V-0210', 'merkez', 3500.0, 500.0);
INSERT INTO depo_stok VALUES ('V-0210', 'sube', 1500.0, 0);
INSERT INTO urun (kod, tur, cap_mm, boy_mm, malzeme, fiyat) VALUES ('V-0212', 'vida', 2.0, 12.0, 'çelik', 0.5);
INSERT INTO depo_stok VALUES ('V-0212', 'merkez', 840.0, 120.0);
INSERT INTO depo_stok VALUES ('V-0212', 'sube', 360.0, 0);
INSERT INTO urun (kod, tur, cap_mm, boy_mm, malzeme, fiyat) VALUES ('V-0310', 'vida', 3.0, 10.0, 'çelik', 0.55);
INSERT INTO depo_stok VALUES ('V-0310', 'merkez', 5600.0, 800.0);
INSERT INTO depo_stok VALUES ('V-0310', 'sube', 2400.0, 0);
INSERT INTO urun (kod, tur, cap_mm, boy_mm, malzeme, fiyat) VALUES ('V-0316', 'vida', 3.0, 16.0, 'paslanmaz', 1.2);
INSERT INTO depo_stok VALUES ('V-0316', 'merkez', 210.0, 30.0);
INSERT INTO depo_stok VALUES ('V-0316', 'sube', 90.0, 0);
INSERT INTO urun (kod, tur, cap_mm, boy_mm, malzeme, fiyat) VALUES ('V-0420', 'vida', 4.0, 20.0, 'çelik', 0.8);
INSERT INTO depo_stok VALUES ('V-0420', 'merkez', 0.0, 0.0);
INSERT INTO depo_stok VALUES ('V-0420', 'sube', 0.0, 0);
INSERT INTO urun (kod, tur, cap_mm, boy_mm, malzeme, fiyat) VALUES ('V-0520', 'vida', 5.0, 20.0, 'paslanmaz', 1.9);
INSERT INTO depo_stok VALUES ('V-0520', 'merkez', 105.0, 15.0);
INSERT INTO depo_stok VALUES ('V-0520', 'sube', 45.0, 0);
INSERT INTO urun (kod, tur, cap_mm, boy_mm, malzeme, fiyat) VALUES ('C-0620', 'cıvata', 6.0, 20.0, 'çelik', 1.1);
INSERT INTO depo_stok VALUES ('C-0620', 'merkez', 1400.0, 200.0);
INSERT INTO depo_stok VALUES ('C-0620', 'sube', 600.0, 0);
INSERT INTO urun (kod, tur, cap_mm, boy_mm, malzeme, fiyat) VALUES ('C-0825', 'cıvata', 8.0, 25.0, 'paslanmaz', 3.4);
INSERT INTO depo_stok VALUES ('C-0825', 'merkez', 28.0, 4.0);
INSERT INTO depo_stok VALUES ('C-0825', 'sube', 12.0, 0);
INSERT INTO urun (kod, tur, cap_mm, boy_mm, malzeme, fiyat) VALUES ('S-0006', 'somun', 6.0, NULL, 'çelik', 0.3);
INSERT INTO depo_stok VALUES ('S-0006', 'merkez', 4200.0, 600.0);
INSERT INTO depo_stok VALUES ('S-0006', 'sube', 1800.0, 0);
