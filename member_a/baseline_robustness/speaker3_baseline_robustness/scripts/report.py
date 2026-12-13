import os,csv,json
from pathlib import Path
from docx import Document
from docx.shared import Pt, Inches,RGBColor
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
os.chdir(Path(__file__).resolve().parents[1])
d=Document();s=d.sections[0];s.left_margin=s.right_margin=Inches(.78);s.top_margin=s.bottom_margin=Inches(.8)
style=d.styles['Normal'];style.font.name='Calibri';style.font.size=Pt(11);style.element.rPr.rFonts.set(qn('w:eastAsia'),'Microsoft YaHei')
s.header.paragraphs[0].text='DS4023     /     EXPERIMENTAL RESULTS                                      SPEAKER 3'
f=s.footer.paragraphs[0];f.add_run('Shanghai pickup alerts     •     ');e=OxmlElement('w:fldSimple');e.set(qn('w:instr'),'PAGE');f._p.append(e)
md=[]
def head(t,new=False):
 h=d.add_heading(t,1 if new else 2);h.paragraph_format.page_break_before=new;md.append('## '+t)
def p(t):d.add_paragraph(t);md.append(t)
def read(n):return list(csv.DictReader(open(n+'.csv',encoding='utf-8-sig')))
def fmt(x):
 try:return f'{float(x):.3f}' if '.' in str(x) else str(x)
 except:return str(x)
def table(headers,rows,width=None):
 data=[headers]+[[fmt(x) for x in row] for row in rows]
 t=d.add_table(rows=0,cols=len(headers));t.style='Table Grid';t.autofit=False
 widths=width or [1.55]+[(5.35)/(len(headers)-1)]*(len(headers)-1)
 for col,w in zip(t.columns,widths):col.width=Inches(w)
 for j,row in enumerate(data):
  for i,(cell,val) in enumerate(zip(t.add_row().cells,row)):
   cell.width=Inches(widths[i]);q=cell.paragraphs[0];q.alignment=int(2 if i else 0);q.paragraph_format.space_after=Pt(3);q.paragraph_format.space_before=Pt(3);q.paragraph_format.line_spacing=1
   r=q.add_run(val);r.bold=j==0;r.font.size=Pt(9)
   if not j:r.font.color.rgb=RGBColor.from_string('FFFFFF')
   el=OxmlElement('w:shd');el.set(qn('w:fill'),'25445B' if not j else ('EFF4F6' if j%2 else 'FFFFFF'));cell._tc.get_or_add_tcPr().append(el)
 data.insert(1,['---']*len(headers));md.append('\n'.join('| '+' | '.join(row)+' |' for row in data))
def simple(n,h):table(h,[list(r.values()) for r in read(n)])
allr=read('baseline_robustness_results')
title='受扰环境下的取件超时预警'
d.add_heading(title,0);md.append('# '+title)
p('共享基线鲁棒性实验   /   上海历史回放   /   主预算 K = 10')
head('混合干扰下，B4 覆盖最多，订单等权 C 提醒最少')
p('8,170 个已知超时订单中，B4 命中 7,758 个，覆盖率 94.96%。相对 EDF 净增 217 个，相对补缺 LR 净增 211 个，同时分别少发 1,299 和 788 条提醒。两项配对区间均高于零。')
p('订单等权 C 命中 7,651 个，覆盖率 93.65%，也超过两个基线。它仅发出 175,946 条提醒，精确率 4.35%，在八个模型中最高。但相对两个基线的覆盖增益区间均跨零。')
head('如何陈述方法改进')
p('B0 已超过 EDF 和 LR，分别高 2.595 和 2.521 个百分点。B4 比 B0 多命中 5 个，少发 576 条提醒。覆盖差仅 +0.061 pp，既有 95% 区间 [−0.332, 0.440]。不能据此宣称边界建模稳定优于原 ETA。B2 在 Mixed 比 B0 少命中 19 个。')
p('订单等权 C 比同体系 Enhanced C 多命中 46 个，提升 0.563 pp，既有区间 [0.214, 1.008]，少发 665 条提醒。这是支持组内方法改进的更直接证据。Original C 在 Mixed 低于两个基线。')
head('读表约定')
p('LR 始终指 Logistic Regression + Imputation（重拟合）。Original C、Enhanced C 和 Order-weighted C 均来自同一重拟合体系。pp 表示百分点。主结论限定在八模型、历史测试、Mixed 和 K=10。')
head('实验协议与复现核验',True)
p('训练期为 2022-05-03 至 08-19。验证期为 08-20 至 09-24，共 2,568,244 个快照、323,731 个合格订单、7,218 个已知超时。历史测试为 09-25 至 10-31，逐场景确认 2,600,831 个快照、332,319 个合格订单、8,170 个已知超时。')
p('直接读取 DS4023_test_A.zip 的五个视图和原验证包。四类干扰种子均为 20261124。未重新抽样干扰。逐行核对区域、半小时、订单三键、remaining 和结局。EDF 取负 remaining。三个预算分别比对有序提醒键摘要，五场景全部相同。')
p('A 分支未发现可用冻结 LR 或完整受扰基线表。按 pickup_pilot.py 重拟合一次。训练快照 SHA-256 与 A 清单匹配。5,453,640 行训练数据无数值缺失。对数值列先用训练中位数补缺，再标准化。waiting 缺失填 159 分钟。其他输入为 remaining、时钟正余弦和独热编码的 region_id，忽略未知区域。LR 不读取 courier_open_orders。')
p('scikit-learn 1.9.1，lbfgs，max_iter=300，默认正则，random_state=None，4 线程，27 次迭代。未用验证或测试标签拟合、选参或删除缺失行。未重训 B、C、D。B2 为 c75，B4 等权融合两个边界 ETA 组件。')
p('调用 A 的 select_alerts 和 stats。每区域每半小时按分数降序、订单号升序，跳过已提醒订单并补位，最多 K 条。Coverage 分母为合格已知超时订单，Precision 分母为已知结局提醒。验证期 560 个未知结局仍可选择。提前量取命中时距截止的分钟数，Early 为提前至少 60 分钟命中占全部已知超时的比例。')
head('表 1   历史测试覆盖率（%）',True)
simple('historical_test_comparison',['Model','Clean','Noise','Missing','Outage','Mixed'])
p('B4 在 Noise、Outage 和 Mixed 领先。Missing 下 B2 为 95.373%，略高于 B4。单项缺失偶尔提高覆盖率，不能据此推断缺失有益。')
head('表 2   Mixed 的命中、成本和增益')
keys='model coverage_pct identified_late precision_pct alerts median_lead_minutes gain_vs_EDF_pp gain_vs_LR_pp'.split()
table(['Model','Cov %','Hits','Prec %','Alerts','Min','Δ EDF','Δ LR'],[[r[k] for k in keys] for r in read('mixed_comparison')],[1.37,.78,.55,.76,.84,.65,.93,.98])
p('最后两列为 pp。各模型命中提前量中位数均为 120 分钟，提前至少一小时的覆盖仍有差异。B2 为 84.798%，B4 为 84.480%，EDF 为 79.045%。')
head('表 3   相对 Clean 的覆盖变化（pp）',True)
simple('robustness_degradation',['Model','Noise','Missing','Outage','Mixed'])
p('EDF 降幅最小，为零。学习模型中 LR 降幅最小，约 0.257 pp。B4 下降 0.367 pp，略大于 B0 的 0.355 pp。')
head('表 4   验证期覆盖率（%，K=10）')
simple('validation_comparison',['Model','Clean','Mixed'])
p('Clean 的 EDF 与 LR 分别命中 6,660 和 6,733 个，复现 A 归档的 92.27% 和 93.28%。这验证了该指标，不能证明模型文件或逐行概率完全相同。Mixed 下 LR 少命中 30 个。验证期 B4 略升，历史期却下降，两个窗口不能合并。')
head('配对分析   /   Mixed，K = 10',True)
table(['Model','Ref','New','Lost','Net','Δ pp','Low','High'],[[r[k] for k in 'model comparator new_hits lost_hits net_hits gain_pp lower95_pp upper95_pp'.split()] for r in read('paired_comparison')])
p('同一超时订单配对。New 和 Lost 分别表示新增与丢失命中。按首次合格日归组，沿用项目 historical.py 的循环 7 日分块 Bootstrap。种子 42，重复 5,000 次，每次抽取 6 块并截至 37 天，按重采样订单分母计算差值，取 2.5% 与 97.5% 分位。')
p('例如 B4 相对 EDF 新增 469 个，同时漏掉 EDF 命中的 252 个。净增掩盖了个体替换。订单等权 C 的两个区间较宽，数据仍容许负差值。')
p('以上为逐对区间，未做多重比较校正。仅一个城市、37 天和固定模拟干扰，无法证明其他时期、城市、故障强度或随机种子下同样有效。提醒数量仅代理工作量，回放命中不等于实际避免超时。')
head('预算敏感性')
p('Mixed 下，K=5 时 B4 与 EDF 分别为 79.39% 和 73.08%。K=20 时为 99.79% 和 99.42%。预算放宽后接近覆盖上限，模型差距缩小。')
figs=[
('1_mixed','图 1   混合干扰下的总体比较','mixed_comparison','点的位置表示覆盖率，横轴放大以便读取微小差异。B4 排第一，B0 紧随。EDF 与 LR 仅差 6 个命中，Original C 比 EDF 少 2 个。排序本身不提供显著性证据。'),
('2_scenarios','图 2   五种场景的覆盖率','historical_test_comparison','横轴是独立场景，连线只帮助追踪同一模型。EDF 水平线来自排序输入保持不变。LR 在 Outage 的覆盖与 Clean 相同，但提醒量从 185,788 变为 185,795。Mixed 下 LR 少命中 21 个。'),
('3_change','图 3   从 Clean 到 Mixed 的变化','robustness_degradation','零线左侧表示下降。本次没有正值。Original C 降幅最大，约 0.649 pp。订单等权 C 的绝对覆盖更高，但降幅大于 Enhanced C。EDF 的稳定性仅适用于截止时间未受扰的设定。'),
('4_cost','图 4   覆盖率与提醒量','mixed_comparison','越靠左提醒越少，越靠上覆盖越高。八个点中只有 B4 与订单等权 C 位于效率前沿。从后者换到 B4，多发 9,107 条提醒，净增 107 个命中。预算是上限，跨轮去重后各模型总量可以不同。'),
('2_all','附图   全部八个模型','historical_test_comparison','加入 B2 和 Enhanced C 后，可以直接检查各自的组内改进。B2 在 Missing 超过 B0，在 Mixed 落后。订单等权 C 在五个场景的点估计均高于 Enhanced C。')]
for file,title,src,note in figs:
 head(title,True);d.add_picture('figures/'+file+'.png',width=Inches(6.85));md.append('!['+title+'](figures/'+file+'.png)');p(note);p('来源为 '+src+'.csv。历史测试 K=10，底表由 A 基线回放与已核对的 B、C 归档结果合并。')
head('Speaker 3   /   Slide takeaways',True)
for line in ['B4 covered 94.96% of late orders under mixed corruption, with 217 more hits and 1,299 fewer alerts than EDF.','EDF was unchanged because the deadline signal stayed intact. Imputed logistic regression lost 0.26 percentage points.','B4 gained only five hits over B0. The paired interval includes zero.','Order weighting improved coverage over Enhanced C by 0.56 points while reducing alert volume.']:p(line)
head('Speaking notes   /   About 45 seconds')
p('We replayed the same orders under five conditions, with up to ten alerts per region every half hour. EDF stayed unchanged because we never corrupted the deadline. Under mixed corruption, B4 reached nearly 95 percent coverage and sent fewer alerts than either shared baseline. But most of that advantage was already present in B0. B4 added just five hits, and the interval includes zero. The clearer improvement came from order weighting. Compared with Enhanced C, it caught 46 more late orders with 665 fewer alerts. So our choice depends on whether we prioritize coverage or a smaller alert workload.')
head('来源与复现',True)
p('仓库 https://github.com/lydia060115/ML-Project 。实时远端连接失败，使用本地固定提交。A 的代码、配置与验证成绩来自 member_a/code/member_a。B、C 采用 Window 2 冻结版本，D 消融和探索性 Hybrid 未列入八模型排名。')
for n,h in dict(json.load(open('source_data/audit.json'))['commits'],hybrid='593da9fdfc0e6eb914ba1b57f9145cf0944bf3b7').items():p(n+'   '+h)
p('source_data/audit.json 保存参数、输入及提醒摘要。lr.joblib 保存训练中位数和流水线。test_*.parquet 与 validation_*.parquet 保存逐行双基线评分。models.json 和 frozen_models.json 记录冻结模型。')
p('历史 B、C 来自 Hybrid-ML/member_hybrid/evaluation_results.csv，与 speaker3_visualization/source_data/historical.csv 的 90 行六指标交叉核对。验证 K=10 来自同目录 validation_results.csv 的 w2。组内区间来自 B4_vs_B0_intervals.csv 和 weighted_vs_enhanced.csv。')
p('在原项目目录结构中依次运行 scripts 下的 run.py、combine.py、validation.py、plots.py 和 report.py。HYBRID_TEST_A 可指定原测试压缩包。保留 B_robustness/inputs、Hybrid-ML 缓存及本地 Git 对象。验证补算需要 LightGBM 4.6.0 与原冻结文件路径。绘图用 Matplotlib，文档用 python-docx。')
for split,views in [('test',['clean','noise_only','missing_only','outage_only','mixed']),('validation',['clean','mixed'])]:
 for v in views:
  head('明细   /   '+split+'   /   '+v,True)
  p('Cov、Prec、Early 单位为 %。Min 为命中提前量中位数。LR 含训练集插补。')
  rows=sorted([r for r in allr if r['split']==split and r['scenario']==v],key=lambda r:(int(r['K']),r['model']))
  table(['Model','K','Hits','Cov','Prec','Alerts','Min','Early'],[[r[k] for k in 'model K identified_late coverage_pct precision_pct alerts median_lead_minutes early_pct'.split()] for r in rows],[1.4,.38,.65,.89,.85,.92,.78,1.01])
d.save('Speaker3_Baseline_Robustness.docx')
Path('FINAL_EXPERIMENT_REPORT.md').write_text('\n\n'.join(md),encoding='utf8')

