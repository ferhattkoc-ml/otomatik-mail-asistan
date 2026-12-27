-- SAHTE stok verisi (SQL Server); depo_stok.kod -> urun.kod. Gerçek veri yoktur. Parti ayırıcı: GO (kur.py işler).
CREATE TABLE dbo.urun (
    kod NVARCHAR(64) NOT NULL PRIMARY KEY, tur NVARCHAR(64) NULL, cap_mm DECIMAL(10,3) NULL, boy_mm DECIMAL(10,3) NULL, malzeme NVARCHAR(64) NULL,
    fiyat DECIMAL(12,4) NOT NULL, aktif BIT NOT NULL DEFAULT 1
);
CREATE TABLE dbo.depo_stok (
    kod NVARCHAR(64) NOT NULL REFERENCES dbo.urun (kod), depo NVARCHAR(64) NOT NULL, eldeki DECIMAL(14,3) NOT NULL, rezerve DECIMAL(14,3) NOT NULL DEFAULT 0,
    PRIMARY KEY (kod, depo)
);
GO
INSERT INTO dbo.urun (kod, tur, cap_mm, boy_mm, malzeme, fiyat) VALUES (N'V-0210', N'vida', 2.0, 10.0, N'çelik', 0.45);
INSERT INTO dbo.depo_stok VALUES (N'V-0210', N'merkez', 3500.0, 500.0);
INSERT INTO dbo.depo_stok VALUES (N'V-0210', N'sube', 1500.0, 0);
INSERT INTO dbo.urun (kod, tur, cap_mm, boy_mm, malzeme, fiyat) VALUES (N'V-0212', N'vida', 2.0, 12.0, N'çelik', 0.5);
INSERT INTO dbo.depo_stok VALUES (N'V-0212', N'merkez', 840.0, 120.0);
INSERT INTO dbo.depo_stok VALUES (N'V-0212', N'sube', 360.0, 0);
INSERT INTO dbo.urun (kod, tur, cap_mm, boy_mm, malzeme, fiyat) VALUES (N'V-0310', N'vida', 3.0, 10.0, N'çelik', 0.55);
INSERT INTO dbo.depo_stok VALUES (N'V-0310', N'merkez', 5600.0, 800.0);
INSERT INTO dbo.depo_stok VALUES (N'V-0310', N'sube', 2400.0, 0);
INSERT INTO dbo.urun (kod, tur, cap_mm, boy_mm, malzeme, fiyat) VALUES (N'V-0316', N'vida', 3.0, 16.0, N'paslanmaz', 1.2);
INSERT INTO dbo.depo_stok VALUES (N'V-0316', N'merkez', 210.0, 30.0);
INSERT INTO dbo.depo_stok VALUES (N'V-0316', N'sube', 90.0, 0);
INSERT INTO dbo.urun (kod, tur, cap_mm, boy_mm, malzeme, fiyat) VALUES (N'V-0420', N'vida', 4.0, 20.0, N'çelik', 0.8);
INSERT INTO dbo.depo_stok VALUES (N'V-0420', N'merkez', 0.0, 0.0);
INSERT INTO dbo.depo_stok VALUES (N'V-0420', N'sube', 0.0, 0);
INSERT INTO dbo.urun (kod, tur, cap_mm, boy_mm, malzeme, fiyat) VALUES (N'V-0520', N'vida', 5.0, 20.0, N'paslanmaz', 1.9);
INSERT INTO dbo.depo_stok VALUES (N'V-0520', N'merkez', 105.0, 15.0);
INSERT INTO dbo.depo_stok VALUES (N'V-0520', N'sube', 45.0, 0);
INSERT INTO dbo.urun (kod, tur, cap_mm, boy_mm, malzeme, fiyat) VALUES (N'C-0620', N'cıvata', 6.0, 20.0, N'çelik', 1.1);
INSERT INTO dbo.depo_stok VALUES (N'C-0620', N'merkez', 1400.0, 200.0);
INSERT INTO dbo.depo_stok VALUES (N'C-0620', N'sube', 600.0, 0);
INSERT INTO dbo.urun (kod, tur, cap_mm, boy_mm, malzeme, fiyat) VALUES (N'C-0825', N'cıvata', 8.0, 25.0, N'paslanmaz', 3.4);
INSERT INTO dbo.depo_stok VALUES (N'C-0825', N'merkez', 28.0, 4.0);
INSERT INTO dbo.depo_stok VALUES (N'C-0825', N'sube', 12.0, 0);
INSERT INTO dbo.urun (kod, tur, cap_mm, boy_mm, malzeme, fiyat) VALUES (N'S-0006', N'somun', 6.0, NULL, N'çelik', 0.3);
INSERT INTO dbo.depo_stok VALUES (N'S-0006', N'merkez', 4200.0, 600.0);
INSERT INTO dbo.depo_stok VALUES (N'S-0006', N'sube', 1800.0, 0);
GO
