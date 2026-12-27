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

-- Birleştirmeli şablon denemesi için ikinci şema: ürün kodu, fiyat ve stok ayrı tablolarda (uydurma adlar, gerçek bir programın şeması değildir).
GO
CREATE TABLE dbo.erp_kart (
    id INT NOT NULL PRIMARY KEY, kod NVARCHAR(64) NOT NULL, grup NVARCHAR(64) NULL
);
GO
CREATE TABLE dbo.erp_fiyat (
    kart_id INT NOT NULL PRIMARY KEY, tutar DECIMAL(14,3) NOT NULL
);
GO
CREATE TABLE dbo.erp_bakiye (
    kart_id INT NOT NULL, depo_no INT NOT NULL, eldeki DECIMAL(14,3) NOT NULL, rezerve DECIMAL(14,3) NOT NULL DEFAULT 0, PRIMARY KEY (kart_id, depo_no)
);
INSERT INTO dbo.erp_kart (id, kod, grup) VALUES (1, N'V-0210', N'vida');
INSERT INTO dbo.erp_fiyat (kart_id, tutar) VALUES (1, 0.45);
INSERT INTO dbo.erp_kart (id, kod, grup) VALUES (2, N'V-0212', N'vida');
INSERT INTO dbo.erp_fiyat (kart_id, tutar) VALUES (2, 0.5);
INSERT INTO dbo.erp_kart (id, kod, grup) VALUES (3, N'V-0310', N'vida');
INSERT INTO dbo.erp_fiyat (kart_id, tutar) VALUES (3, 0.55);
INSERT INTO dbo.erp_kart (id, kod, grup) VALUES (4, N'V-0316', N'vida');
INSERT INTO dbo.erp_fiyat (kart_id, tutar) VALUES (4, 1.2);
INSERT INTO dbo.erp_kart (id, kod, grup) VALUES (5, N'V-0420', N'vida');
INSERT INTO dbo.erp_fiyat (kart_id, tutar) VALUES (5, 0.8);
INSERT INTO dbo.erp_kart (id, kod, grup) VALUES (6, N'V-0520', N'vida');
INSERT INTO dbo.erp_fiyat (kart_id, tutar) VALUES (6, 1.9);
INSERT INTO dbo.erp_kart (id, kod, grup) VALUES (7, N'C-0620', N'cıvata');
INSERT INTO dbo.erp_fiyat (kart_id, tutar) VALUES (7, 1.1);
INSERT INTO dbo.erp_kart (id, kod, grup) VALUES (8, N'C-0825', N'cıvata');
INSERT INTO dbo.erp_fiyat (kart_id, tutar) VALUES (8, 3.4);
INSERT INTO dbo.erp_kart (id, kod, grup) VALUES (9, N'S-0006', N'somun');
INSERT INTO dbo.erp_fiyat (kart_id, tutar) VALUES (9, 0.3);
INSERT INTO dbo.erp_bakiye (kart_id, depo_no, eldeki, rezerve) VALUES (1, 1, 3500.0, 500.0);
INSERT INTO dbo.erp_bakiye (kart_id, depo_no, eldeki, rezerve) VALUES (1, 2, 1500.0, 0);
INSERT INTO dbo.erp_bakiye (kart_id, depo_no, eldeki, rezerve) VALUES (2, 1, 840.0, 120.0);
INSERT INTO dbo.erp_bakiye (kart_id, depo_no, eldeki, rezerve) VALUES (2, 2, 360.0, 0);
INSERT INTO dbo.erp_bakiye (kart_id, depo_no, eldeki, rezerve) VALUES (3, 1, 5600.0, 800.0);
INSERT INTO dbo.erp_bakiye (kart_id, depo_no, eldeki, rezerve) VALUES (3, 2, 2400.0, 0);
INSERT INTO dbo.erp_bakiye (kart_id, depo_no, eldeki, rezerve) VALUES (4, 1, 210.0, 30.0);
INSERT INTO dbo.erp_bakiye (kart_id, depo_no, eldeki, rezerve) VALUES (4, 2, 90.0, 0);
INSERT INTO dbo.erp_bakiye (kart_id, depo_no, eldeki, rezerve) VALUES (5, 1, 0.0, 0.0);
INSERT INTO dbo.erp_bakiye (kart_id, depo_no, eldeki, rezerve) VALUES (5, 2, 0.0, 0);
INSERT INTO dbo.erp_bakiye (kart_id, depo_no, eldeki, rezerve) VALUES (6, 1, 105.0, 15.0);
INSERT INTO dbo.erp_bakiye (kart_id, depo_no, eldeki, rezerve) VALUES (6, 2, 45.0, 0);
INSERT INTO dbo.erp_bakiye (kart_id, depo_no, eldeki, rezerve) VALUES (7, 1, 1400.0, 200.0);
INSERT INTO dbo.erp_bakiye (kart_id, depo_no, eldeki, rezerve) VALUES (7, 2, 600.0, 0);
INSERT INTO dbo.erp_bakiye (kart_id, depo_no, eldeki, rezerve) VALUES (8, 1, 28.0, 4.0);
INSERT INTO dbo.erp_bakiye (kart_id, depo_no, eldeki, rezerve) VALUES (8, 2, 12.0, 0);
INSERT INTO dbo.erp_bakiye (kart_id, depo_no, eldeki, rezerve) VALUES (9, 1, 4200.0, 600.0);
INSERT INTO dbo.erp_bakiye (kart_id, depo_no, eldeki, rezerve) VALUES (9, 2, 1800.0, 0);
