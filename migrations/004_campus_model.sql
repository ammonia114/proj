-- Register the supplied GLB and retain any active model selected by an administrator.
INSERT OR IGNORE INTO campus_areas(id,name,region) VALUES
 ('zhicheng-road','致诚路','北门'),
 ('xinya-road','信雅路','北门'),
 ('basketball','篮球场','北门'),
 ('volleyball','排球场','北门'),
 ('tennis','网球场','北门'),
 ('pickleball','匹克球场','北门');
INSERT INTO campus_maps(kind,title,filename,active,camera,created_at)
SELECT 'model','绍兴校区 3D 校园 · v1','hdu-shaoxing-campus-v1.glb',
       NOT EXISTS(SELECT 1 FROM campus_maps WHERE kind='model' AND active=1),
       '{"position":[0,306,579],"target":[0,7,-20],"north":[-1,0]}',CAST(strftime('%s','now') AS INTEGER);
WITH anchors(area_id,node,x,y,z) AS (VALUES
 ('zhixing-avenue','zhixing_avenue',0,1.5,119),
 ('zhicheng-road','zhicheng_road',-248,1,-4),
 ('xinya-road','xinya_road',-256,1,-129),
 ('west-gate','west_gate',0,6,201),
 ('east-gate','east_gate',0,6,-202),
 ('north-gate','north_gate',-283,6,-116),
 ('south-gate','south_gate',283,6,-50),
 ('yangming-bridge','yangming_bridge',-246,5,17.569124668435013),
 ('qiuxin-bridge','qiuxin_bridge',-25,5,39.19181051786431),
 ('shouzheng-bridge','shouzheng_bridge',25,5,40.0),
 ('lixing-bridge','lixing_bridge',135,5,7.8),
 ('duxue-bridge','duxue_bridge',246,5,11.689655172413794),
 ('chuangzhi','chuangzhi',-147,25,-62),
 ('jingcheng','jingcheng',146,25,-62),
 ('zhengxin','zhengxin',0,33,-55),
 ('shaoxin','shaoxin_residences',-135,36,-158),
 ('shaowei','shaoweitang',-46,17,-157),
 ('shaoxian','shaoxian_apartments',157,41,-157),
 ('jingyue','jingyue',-166,18,131),
 ('qingyue','qingyue',64,17,143),
 ('xinyue','xinyue',187,23,136),
 ('basketball','basketball',-243,2.6,-38),
 ('volleyball','volleyball',-243,2.6,-75),
 ('tennis','tennis',-243,2.6,-113),
 ('pickleball','pickleball',-243,2.6,-157))
INSERT INTO map_points(map_id,area_id,node,x,y,z)
SELECT m.id,a.area_id,a.node,a.x,a.y,a.z FROM campus_maps m CROSS JOIN anchors a
WHERE m.filename='hdu-shaoxing-campus-v1.glb';
WITH plan_positions(area_id,x,y) AS (VALUES
 ('zhicheng-road',0.168519,0.407733),
 ('xinya-road',0.190741,0.212654),
 ('basketball',0.187963,0.344464),
 ('volleyball',0.20463,0.29174),
 ('tennis',0.212963,0.242531),
 ('pickleball',0.261111,0.205624))
INSERT OR IGNORE INTO map_points(map_id,area_id,x,y)
SELECT m.id,p.area_id,p.x,p.y FROM campus_maps m CROSS JOIN plan_positions p
WHERE m.filename='hdu-guide-2026.webp';
