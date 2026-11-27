INSERT INTO campus_areas(id,name,aliases,region,handoff) VALUES
 ('north-gate','北门','校区北门','北门',1),
 ('shaowei','绍味堂','食堂','东门',0),
 ('shaoxian','绍贤雅居','','东门',0),
 ('jingcheng','精诚楼','','南门',0),
 ('qingyue','青越文化活动中心','文化活动中心','西门',0),
 ('xinyue','芯越科创中心','科创中心','南门',0),
 ('yangming-bridge','阳明桥','','北门',0),
 ('qiuxin-bridge','求新桥','','西门',0),
 ('shouzheng-bridge','守正桥','','西门',0),
 ('lixing-bridge','力行桥','','南门',0),
 ('duxue-bridge','笃学桥','','南门',0);
INSERT INTO campus_maps(kind,title,filename,active,created_at)
VALUES ('plan','校园总图 · 校方报到指南','hdu-guide-2026.webp',1,1789488000);
INSERT INTO map_points(map_id,area_id,x,y)
SELECT id, 'west-gate', .511,.87 FROM campus_maps WHERE filename='hdu-guide-2026.webp';
INSERT INTO map_points(map_id,area_id,x,y)
SELECT m.id,a.id,
 CASE a.id WHEN 'east-gate' THEN .511 WHEN 'south-gate' THEN .844 WHEN 'north-gate' THEN .167
 WHEN 'zhixing-avenue' THEN .51 WHEN 'zhengxin' THEN .508 WHEN 'chuangzhi' THEN .262
 WHEN 'shaoxin' THEN .31 WHEN 'jingyue' THEN .37 WHEN 'shaowei' THEN .458
 WHEN 'shaoxian' THEN .656 WHEN 'jingcheng' THEN .688 WHEN 'qingyue' THEN .659
 WHEN 'xinyue' THEN .851 WHEN 'yangming-bridge' THEN .192 WHEN 'qiuxin-bridge' THEN .476
 WHEN 'shouzheng-bridge' THEN .561 WHEN 'lixing-bridge' THEN .683 WHEN 'duxue-bridge' THEN .822 END,
 CASE a.id WHEN 'east-gate' THEN .201 WHEN 'south-gate' THEN .352 WHEN 'north-gate' THEN .268
 WHEN 'zhixing-avenue' THEN .721 WHEN 'zhengxin' THEN .306 WHEN 'chuangzhi' THEN .317
 WHEN 'shaoxin' THEN .174 WHEN 'jingyue' THEN .615 WHEN 'shaowei' THEN .177
 WHEN 'shaoxian' THEN .151 WHEN 'jingcheng' THEN .325 WHEN 'qingyue' THEN .63
 WHEN 'xinyue' THEN .637 WHEN 'yangming-bridge' THEN .446 WHEN 'qiuxin-bridge' THEN .486
 WHEN 'shouzheng-bridge' THEN .484 WHEN 'lixing-bridge' THEN .447 WHEN 'duxue-bridge' THEN .44 END
 FROM campus_maps m CROSS JOIN campus_areas a
 WHERE m.filename='hdu-guide-2026.webp' AND a.id NOT IN ('west-gate','shaoxin-4');
