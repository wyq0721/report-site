### 发生了什么问题？ | Describe the issue that occurred.

本 issue 汇总 Array / VArray 越界与优化正确性排查（起因见 [cangjie_compiler#1346](https://gitcode.com/Cangjie/cangjie_compiler/issues/1346)）中两个团队发现的全部问题，跟踪各责任田的修复进度，并记录已经检视过的范围。

**可筛选的完整报表（按严重性、责任田、修复状态筛选，含检视覆盖矩阵）：https://wyq0721.github.io/report-site/reports/security-audit/array-oob-tracker/**

本正文由脚本生成：每天自动核对一次 issue / PR 状态，有变化时更新；提交新 issue 后立即更新。正文更新时间：2026-12-10 10:35（北京时间）。请不要手工编辑正文，修改意见请回复评论。

### 期望行为是什么？ | What is the expected behavior?

下表所列问题全部修复，并在修复 PR 中带上覆盖 O0 / O1 / O2 / Os / Oz 五个级别的回归用例。

### 如何复现该缺陷 | How to reproduce the bug

每个问题的最小复现、触发条件和受影响的优化级别见对应 issue；尚未提单的问题见报表中的展开说明。

### 其他补充信息 | Additional information

见下方“问题跟踪表”“检视覆盖”“排查计划”三节。

### cjc版本信息 | cjc version information

复现基于 nightly `1.3.0-alpha.20261208001013 (cjnative)`，平台：x86_64 Linux；数组审计组的原始结果在 aarch64 上取得。

### 分支版本信息 | Branch version information

- [x] dev
- [ ] main
- [ ] release/1.0
- [ ] release/OpenHarmony-release-6.0

### 问题跟踪表

共 40 项。**安全问题 12（未修复 12）、疑似安全 10（未修复 10）**、功能缺陷 18；按严重性：严重 8、高 10、中 17、低 5。表格按安全分类、再按严重性排序。未提单 0、待修复 30、修复中 10、PR 已合入 0、已修复 0、已关闭 0。

| 安全分类 | 严重性 | 问题 | 责任田 | 发现方 | issue | 修复状态 / PR | O0 O1 O2 Os Oz |
|---|---|---|---|---|---|---|---|
| **安全问题** | 严重 | 按字符串前缀判断是否同包，依赖库升级后堆越界写 | CodeGen | 白盒检视组 | [cangjie_compiler#1444](https://gitcode.com/Cangjie/cangjie_compiler/issues/1444) | 修复中：[!2494](https://gitcode.com/Cangjie/cangjie_compiler/merge_requests/2494) open | `✓ ✓ ✗ ✗ ✗` |
| **安全问题** | 严重 | cj-pea 把跨迭代存活的对象放进同一个 alloca | LLVM 优化 | 白盒检视组 | [llvm-project#231](https://gitcode.com/Cangjie/llvm-project/issues/231) | 修复中：[!723](https://gitcode.com/Cangjie/llvm-project/merge_requests/723) open、[!2717](https://gitcode.com/Cangjie/cangjie_test/merge_requests/2717) open | `✓ ✗ ✗ ✗ ✗` |
| **安全问题** | 严重 | 连续置 None 被合并成 memset，写屏障丢失，GC 漏标 | LLVM GC | 白盒检视组 | [llvm-project#242](https://gitcode.com/Cangjie/llvm-project/issues/242) | 修复中：[!727](https://gitcode.com/Cangjie/llvm-project/merge_requests/727) open | `✓ ✓ ✗ ✗ ✗` |
| **安全问题** | 严重 | cj-simple-range-analysis 漏处理 UGE / UGT，删掉 arr[x-1] 的边界检查 | LLVM 优化 | 数组审计组 | [llvm-project#245](https://gitcode.com/Cangjie/llvm-project/issues/245) | 修复中：[!725](https://gitcode.com/Cangjie/llvm-project/merge_requests/725) open | `✓ ✓ ✗ ✓ ✓` |
| **安全问题** | 严重 | cj-simple-opt 把数组中任意元素当作非负的长度 | LLVM 优化 | 数组审计组 | [llvm-project#246](https://gitcode.com/Cangjie/llvm-project/issues/246) | 修复中：[!726](https://gitcode.com/Cangjie/llvm-project/merge_requests/726) open | `✓ ✓ ✗ ✓ ✓` |
| **安全问题** | 严重 | cj-simple-opt 对加法、乘法不检查 nsw | LLVM 优化 | 数组审计组 | [llvm-project#247](https://gitcode.com/Cangjie/llvm-project/issues/247) | 修复中：[!726](https://gitcode.com/Cangjie/llvm-project/merge_requests/726) open | `✓ ✓ ✗ ✓ ✓` |
| **安全问题** | 严重 | cj-simple-opt ICmpOptimization 三处误判 | LLVM 优化 | 数组审计组 | [llvm-project#248](https://gitcode.com/Cangjie/llvm-project/issues/248) | 修复中：[!726](https://gitcode.com/Cangjie/llvm-project/merge_requests/726) open | `✓ ✓ ✗ ✓ ✓` |
| **安全问题** | 严重 | Array.skip(0) 对切片保留旧 start，越界读写堆 | 标准库 | 数组审计组 | [cangjie_runtime#1349](https://gitcode.com/Cangjie/cangjie_runtime/issues/1349) | 待修复 | `✗ ✗ ✗ ✗ ✗` |
| **安全问题** | 高 | cj-barrier-opt 对定长拷贝误删写屏障 | LLVM GC | 两组都有 | [llvm-project#230](https://gitcode.com/Cangjie/llvm-project/issues/230) | 待修复：[!720](https://gitcode.com/Cangjie/llvm-project/merge_requests/720) closed | `· · · · ·` |
| **安全问题** | 高 | IRCE 在循环拆分失败时仍折叠范围检查 | LLVM 优化 | 两组都有 | [llvm-project#232](https://gitcode.com/Cangjie/llvm-project/issues/232) | 待修复 | `· · · · ·` |
| **安全问题** | 高 | TypeInfo 推断不检查被调者，写屏障被降级 | LLVM GC | 白盒检视组 | [llvm-project#235](https://gitcode.com/Cangjie/llvm-project/issues/235) | 待修复 | `· · · · ·` |
| **安全问题** | 高 | VArray<T, $0> 构造循环向 0 字节数组写入 | CodeGen | 数组审计组 | [cangjie_compiler#1473](https://gitcode.com/Cangjie/cangjie_compiler/issues/1473) | 待修复 | `✗ ✗ ✗ ✗ ✗` |
| 疑似安全 | 高 | GetRefToArrayElem 把元素读取挪到写之后 | CHIR 优化 | 数组审计组 | [cangjie_compiler#1474](https://gitcode.com/Cangjie/cangjie_compiler/issues/1474) | 待修复 | `✓ ✓ ✗ ✗ ✗` |
| 疑似安全 | 高 | GetRefToArrayElem 跨 lambda 改写，闭包读到未初始化内存 | CHIR 优化 | 数组审计组 | [cangjie_compiler#1475](https://gitcode.com/Cangjie/cangjie_compiler/issues/1475) | 待修复 | `✓ ✓ ✗ ✗ ✗` |
| 疑似安全 | 高 | ArrayListConstStartOpt 假设底层数组 start 为 0 | CHIR 优化 | 数组审计组 | [cangjie_runtime#1350](https://gitcode.com/Cangjie/cangjie_runtime/issues/1350) | 待修复 | `✗ ✗ ✗ ✗ ✗` |
| 疑似安全 | 高 | RLE 不处理 VARRAY_SET，读到旧的结构体快照 | CHIR 优化 | 数组审计组 | [cangjie_compiler#1476](https://gitcode.com/Cangjie/cangjie_compiler/issues/1476) | 待修复 | `✓ ✓ ✗ ✗ ✗` |
| 疑似安全 | 高 | PEA 栈化 NewObjArray 后，循环内不再清零 | LLVM 优化 | 数组审计组 | [llvm-project#249](https://gitcode.com/Cangjie/llvm-project/issues/249) | 待修复 | `✓ ✓ ✗ ✗ ✗` |
| 疑似安全 | 中 | VArray(repeat:) 初值为形参时调用空闭包 | CodeGen | 白盒检视组 | [cangjie_compiler#1465](https://gitcode.com/Cangjie/cangjie_compiler/issues/1465) | 待修复 | `✗ ✗ ✗ ✗ ✗` |
| 疑似安全 | 中 | cj-barrier-split 区间不从 0 开始时计入区间外的引用 | LLVM GC | 两组都有 | [llvm-project#233](https://gitcode.com/Cangjie/llvm-project/issues/233) | 待修复 | `· · · · ·` |
| 疑似安全 | 中 | cj-object-reuse-opt 生命周期计算忽略循环回边 | LLVM 优化 | 两组都有 | [llvm-project#237](https://gitcode.com/Cangjie/llvm-project/issues/237) | 待修复 | `· · · · ·` |
| 疑似安全 | 中 | VArray 元素数被截断为 16 位，跨包泛型运行时 abort | CodeGen | 数组审计组 | [cangjie_compiler#1480](https://gitcode.com/Cangjie/cangjie_compiler/issues/1480) | 待修复 | `✗ ✗ ✗ ✗ ✗` |
| 疑似安全 | 中 | ArrayList 的 skip(0)、闭区间切片、add(all: self) 数据错误 | 标准库 | 数组审计组 | [cangjie_runtime#1191](https://gitcode.com/Cangjie/cangjie_runtime/issues/1191) | 修复中：[!2088](https://gitcode.com/Cangjie/cangjie_runtime/merge_requests/2088) open、[!2678](https://gitcode.com/Cangjie/cangjie_test/merge_requests/2678) open | `✗ ✗ ✗ ✗ ✗` |
| 功能缺陷 | 高 | Devirtualization 包关系方向反了，O2 调用父类实现 | CHIR 优化 | 白盒检视组 | [cangjie_compiler#1448](https://gitcode.com/Cangjie/cangjie_compiler/issues/1448) | 待修复 | `✓ ✓ ✗ ✗ ✗` |
| 功能缺陷 | 中 | GetOrCreateTypeInfo 并发互相等待，进程挂起 | 运行时 | 白盒检视组 | [cangjie_runtime#1321](https://gitcode.com/Cangjie/cangjie_runtime/issues/1321) | 待修复 | `✗ · ✗ · ·` |
| 功能缺陷 | 中 | cj-simple-opt 浮点转整数快速路径（仅 AArch64） | LLVM 优化 | 白盒检视组 | [llvm-project#234](https://gitcode.com/Cangjie/llvm-project/issues/234) | 待修复 | `· · · · ·` |
| 功能缺陷 | 中 | cj-loop-float-opt 超过 2^53 后结果与 IEEE 754 不同 | LLVM 优化 | 白盒检视组 | [llvm-project#236](https://gitcode.com/Cangjie/llvm-project/issues/236) | 待修复 | `✓ ✓ ✗ ✗ ✓` |
| 功能缺陷 | 中 | 运行时函数被标为 speculatable，循环内 x as I 被提前执行后 abort | LLVM 运行时约定 | 白盒检视组 | [llvm-project#244](https://gitcode.com/Cangjie/llvm-project/issues/244) | 待修复 | `✓ ✗ ✗ ✗ ✗` |
| 功能缺陷 | 中 | 编译期求值的 VArray 越界判断差 1，编译器崩溃 | CHIR 编译期求值 | 数组审计组 | [cangjie_compiler#1481](https://gitcode.com/Cangjie/cangjie_compiler/issues/1481) | 待修复 | `✓ ! ! ✓ ✓` |
| 功能缺陷 | 中 | 编译期求值不检查多维 VArray 的外层下标 | CHIR 编译期求值 | 数组审计组 | [cangjie_compiler#1481](https://gitcode.com/Cangjie/cangjie_compiler/issues/1481) | 待修复 | `! ! ! ! !` |
| 功能缺陷 | 中 | try 内 VArray 构造 lambda 抛出的异常 catch 不到 | CodeGen | 数组审计组 | [cangjie_compiler#1478](https://gitcode.com/Cangjie/cangjie_compiler/issues/1478) | 待修复 | `✗ ✗ ✗ ✗ ✗` |
| 功能缺陷 | 中 | 结构体对齐后大小回绕，CJFillMetadata 32 位计数器死循环 | LLVM GC | 两组都有 | [llvm-project#239](https://gitcode.com/Cangjie/llvm-project/issues/239) | 待修复 | `! ! ! ! !` |
| 功能缺陷 | 中 | CPointer<VArray>.write 写入的是栈地址 | CodeGen | 数组审计组 | [cangjie_compiler#1479](https://gitcode.com/Cangjie/cangjie_compiler/issues/1479) | 待修复 | `✗ ✗ ✗ ✗ ✗` |
| 功能缺陷 | 中 | ARM64 C FFI 把含 VArray 的 @C struct 当成非 HFA | CodeGen | 数组审计组 | [cangjie_compiler#1483](https://gitcode.com/Cangjie/cangjie_compiler/issues/1483) | 待修复 | `· · · · ·` |
| 功能缺陷 | 中 | Array.clone(range) 步长为 Int64.Min 时尺寸回绕为 0 | 标准库 | 数组审计组 | [cangjie_runtime#1377](https://gitcode.com/Cangjie/cangjie_runtime/issues/1377) | 待修复 | `✗ ✗ ✗ ✗ ✗` |
| 功能缺陷 | 中 | ArrayDeque.grow 的 copyTo 参数写反，元素丢失 | 标准库 | 数组审计组 | [cangjie_runtime#914](https://gitcode.com/Cangjie/cangjie_runtime/issues/914) | 修复中：[!1961](https://gitcode.com/Cangjie/cangjie_test/merge_requests/1961) open、[!1817](https://gitcode.com/Cangjie/cangjie_runtime/merge_requests/1817) closed、[!39](https://gitcode.com/Cangjie/proposal/merge_requests/39) open | `✗ ✗ ✗ ✗ ✗` |
| 功能缺陷 | 低 | ConstAnalysis 中 OR 常量折叠误写为 && | CHIR 优化 | 白盒检视组 | [cangjie_compiler#1429](https://gitcode.com/Cangjie/cangjie_compiler/issues/1429) | 待修复 | `· · · · ·` |
| 功能缺陷 | 低 | checkedMod 对 Int64.Min % -1 返回 None | CodeGen | 白盒检视组 | [cangjie_compiler#1449](https://gitcode.com/Cangjie/cangjie_compiler/issues/1449) | 修复中：[!2495](https://gitcode.com/Cangjie/cangjie_compiler/merge_requests/2495) open、[!2729](https://gitcode.com/Cangjie/cangjie_test/merge_requests/2729) open | `✗ ✗ ✗ ✗ ✗` |
| 功能缺陷 | 低 | place-safepoints 嵌套循环计数回绕后不插 poll | LLVM GC | 白盒检视组 | [llvm-project#241](https://gitcode.com/Cangjie/llvm-project/issues/241) | 待修复 | `· · · · ·` |
| 功能缺陷 | 低 | ConstAnalysis 把不抛异常的 Array.get 当作越界报错 | CHIR 优化 | 数组审计组 | [cangjie_compiler#1482](https://gitcode.com/Cangjie/cangjie_compiler/issues/1482) | 待修复 | `! ! ! ! !` |
| 功能缺陷 | 低 | ArrayLambdaOpt 去掉了 zeroValue<Nothing> 应抛的异常 | CHIR 优化 | 数组审计组 | [cangjie_compiler#1484](https://gitcode.com/Cangjie/cangjie_compiler/issues/1484) | 待修复 | `✓ ✓ ✗ ✗ ✗` |

五级结果：✗ 运行错误，! 编译期故障，✓ 正确，– 不适用，· 未用仓颉源码端到端复现（只有 IR 级或源码分析）。

### 安全分类口径

安全分类独立于严重性，用来决定响应顺序：安全问题最先处理，疑似安全其次（由安全责任人排查后确认或降为功能缺陷），功能缺陷可以放缓。安全问题＝safe 代码可触发的内存越界读写、悬挂引用、对象被覆盖，以及边界检查、GC 写屏障被删除或降级（即使尚未证实具体的越界访问）；疑似安全＝检查、清零或别名约束被去掉，读写落在不该访问的对象或旧数据上，但尚未证明访问到对象以外的内存；功能缺陷＝只算错值、误报编译错误、编译器自身崩溃或卡死、只在 unsafe 代码或 FFI 下出错。

### 严重性口径

在 #1346 汇总的高 / 中 / 低三级之上新增“严重”一级，口径参照 Rust 编译器对 I-unsound 的处理：safe 代码被编译出内存不安全行为，视为最严重的一类缺陷，优先处理。严重＝已复现的内存越界读写、悬挂引用或对象被覆盖；高＝静默算错，或安全机制被删除；中＝崩溃、挂死，或只在 unsafe、特定平台下出错；低＝误报，或当前触发不到。

### 检视覆盖

按“检视单元（pass / 阶段）× 风险模式”记录已经检视过的范围，查过没问题的也保留，新增风险模式后所有适用单元自动变为“未检视”。当前 64 个单元、7 类风险模式：发现问题 39 格、存疑 23 格、检视无问题 29 格、**适用但未检视 50 格**。逐格明细见报表。

| 风险模式 | 加入日期 | 未检视单元 |
|---|---|---|
| R1 分析未收敛就改写 IR | 2026-12-01 | 9：RedundantGetOrThrowElimination、RedundantLoadElimination（ReachingDefinitionAnalysis）、UselessAllocateElimination、GetRefToArrayElem、Devirtualization、cj-gcinstr-replace / restore 等 |
| R2 删除安全机制的条件不保守 | 2026-12-01 | 3：ClosureConversion、MemCpyOpt / LoopIdiomRecognize（与 GC 写入的交互）、cj-object-reuse-opt |
| R3 安全检查或异常边缺失、生成错误 | 2026-12-01 | 5：ClosureConversion、CPointer intrinsic（read / write）、cj-runtime-lowering（含 EscapeScope）、cj-simple-opt、数组分配入口（CJ_MCC_NewArray* / NewObjArray / NewArrayGeneric / NewLocal*Array） |
| R4 给下游的标注或别名信息错误 | 2026-12-01 | 3：TypeInfo 生成（字段数、尺寸）、cj-runtime-lowering（含 EscapeScope）、cj-pea |
| R5 分析漏处理内存写入或别名 | 2026-12-09 | 10：ConstAnalysis、ConstPropagation、UselessAllocateElimination、ArrayListConstStartOpt、FunctionInline、编译期求值（BCHIRInterpreter / CHIR2BCHIR） 等 |
| R6 对标准库、运行时的硬编码假设 | 2026-12-09 | 12：GetRefToArrayElem、Devirtualization、ArrayLambdaOpt、编译期求值（BCHIRInterpreter / CHIR2BCHIR）、下标、溢出检查 lowering、VArray 构造（VArrayBuilder） 等 |
| R7 整数截断、尺寸回绕 | 2026-12-09 | 8：ValueRangeAnalysis / RangePropagation、下标、溢出检查 lowering、cj-barrier-split、cj-pea、cj-object-reuse-opt、cj-loop-float-opt 等 |

测试维度中未完成的项：

- 优化级别：按 pass 生效等级测试（优化等级 × pass 清单）（部分覆盖）
- 平台：aarch64（部分覆盖）
- 数组类型：RawArray / ArrayDeque / 切片（部分覆盖）
- 数组类型：CPointer<VArray> / @C struct 中的 VArray（部分覆盖）
- 访问上下文：try 块内（部分覆盖）
- 访问上下文：const 编译期求值（部分覆盖）
- 访问上下文：闭包捕获后访问（部分覆盖）
- 访问上下文：跨包、依赖库升级不重编（部分覆盖）
- 下标形式：x±c、x|c、a.size+K（部分覆盖）
- 下标形式：从数组读出的值（部分覆盖）
- 下标形式：有符号判断之后的值（未覆盖）
- 访问之间的关系：同一函数两次关联访问（先判断或访问，再访问）（未覆盖）
- 访问之间的关系：常量下标与运行时下标交替读写（部分覆盖）
- 溢出策略：@OverflowWrapping（部分覆盖）
- 溢出策略：--int-overflow=wrapping（未覆盖）
- 整数宽度：Int32 / UInt32 作下标（未覆盖）
- 尺寸边界：空数组、长度 1（部分覆盖）
- 尺寸边界：VArray $0（部分覆盖）
- 尺寸边界：2^16 元素（部分覆盖）
- 尺寸边界：2GB~4GB 类型（未覆盖）
- 运行时环境：多线程并发（部分覆盖）
- 差分手段：逐个关闭 pass 差分（部分覆盖）
- 差分手段：编译期求值与运行时差分（未覆盖）
- 差分手段：最小触发 pass 组合（逐步删 pass）（部分覆盖）
- 差分手段：自定义流水线（只开部分 pass）组合测试（未覆盖）
- 编译开关组合：生成式语料 × 开关组合（未覆盖）

### 排查计划

| 编号 | 事项 | 承担方 | 状态 |
|---|---|---|---|
| P1 | 逐个关闭 pass，定位已复现问题的根因 | 白盒检视组 | 进行中 |
| P2 | 审计并提交尚未提单的问题 | 白盒检视组（审计会话） | 进行中 |
| P3 | 用例矩阵增加关联访问 | 白盒检视组 | 未开始 |
| P4 | 写操作 × 数据流分析核对表（R5） | 白盒检视组 | 未开始 |
| P5 | 编译器对标准库、运行时的硬编码假设（R6） | 白盒检视组 | 未开始 |
| P6 | 整数截断与尺寸回绕（R7） | 白盒检视组 | 未开始 |
| P7 | 编译期求值与运行时差分 | 白盒检视组 | 未开始 |
| P8 | 异常边核对表（R3） | 白盒检视组 | 未开始 |
| P9 | 对方源码分析条目复现到 B 级以上 | 两组 | 未开始 |
| P10 | 我方语料在 aarch64 上运行 | 数组审计组 | 未开始 |
| P12 | 运行时数组 intrinsic 实现检视 | 白盒检视组 | 进行中 |
| P13 | 优化等级 × pass 清单 | 白盒检视组 | 已完成 |
| P14 | pass 组合差分 | 白盒检视组 | 进行中 |
| P11 | r3.cj 大矩阵逐个关闭 pass 差分 | 白盒检视组 | 搁置 |

### 新提 issue 的要素

新问题按仓库 bug-report 模板填写，并在模板之后增加：影响与严重性、触发条件、受影响的优化级别与平台、定位证据（关闭哪个 pass 后消失、源码位置）、关联 issue 与查重结论、证据等级、发现团队。
