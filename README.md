# PL/0 编译器

一个用 Python 实现的 PL/0 语言编译器，支持完整的编译流程：词法分析、语法分析、语义分析、中间代码生成、代码优化、目标代码生成和虚拟机执行。

## 功能特性

- 词法分析：识别关键字、标识符、常量、运算符和分隔符
- 语法分析：递归下降解析，支持错误恢复
- 语义分析：类型检查、作用域管理、符号表构建
- 中间代码生成：四元式（Quadruple）和三元式（Triple）
- 代码优化：常量传播、公共子表达式消除、死代码消除、循环不变式外提
- 目标代码生成：生成 PL/0 虚拟机指令
- 虚拟机执行：解释执行目标代码
- Web UI：基于 Flask 的交互式界面

## 项目结构
.
├── lexical_analysis.py # 词法分析器
├── parser_fixed.py # 语法分析器
├── pl0_frontend_onepass.py # 单遍前端（AST + 符号表）
├── semantic_quad_codegen_onepass.py # 语义分析 + 四元式生成
├── semantic_triple_codegen_onepass.py # 语义分析 + 三元式生成
├── quad_optimizer.py # 四元式优化器
├── target_codegen.py # 目标代码生成器 + 虚拟机
├── ui_server.py # Web UI 服务器
├── pl0_ui.html # 前端界面
├── main.py # 命令行主程序
├── 调用三元式.py # 三元式版主程序
└── test*.txt # 测试文件

text

## 使用方法

### 命令行方式

```bash
# 四元式版编译
python main.py test.txt

# 三元式版编译
python 调用三元式.py test.txt
Web UI 方式
bash
# 启动服务器
python ui_server.py

# 浏览器访问
http://127.0.0.1:5000
API 接口
POST /api/compile
编译源代码，返回完整的编译结果。

请求体：

json
{
    "source": "program test; begin end.",
    "optimize_mode": "all"
}
optimize_mode 可选值：

none：无优化

local：局部优化

global：全局优化

loop：循环优化

all：全部优化

POST /api/vm_run
执行编译后的目标代码，支持输入数据。

请求体：

json
{
    "source": "program test; begin read(a); write(a); end.",
    "stdin": "42",
    "optimize_mode": "none",
    "max_instructions": 500
}
虚拟机指令集
指令	格式	说明
LIT	LIT 0, a	将常量 a 压栈
LOD	LOD L, a	将变量 a 加载到栈顶
STO	STO L, a	将栈顶值存储到变量 a
CAL	CAL L, a	调用过程 a
INT	INT 0, a	分配 a 个栈空间
JMP	JMP 0, a	无条件跳转到 a
JPC	JPC 0, a	条件跳转（栈顶为真时跳转）
OPR	OPR 0, a	算术运算（a 为操作码）
RED	RED L, a	读整数到变量 a
WRT	WRT 0, 0	输出栈顶整数
HLT	HLT 0, 0	停机
OPR 操作码：

0: RET (返回)

1: NEG (取负)

2: ADD (加法)

3: SUB (减法)

4: MUL (乘法)

5: DIV (除法)

6: ODD (奇偶判断)

8: EQL (等于)

9: NEQ (不等于)

10: LSS (小于)

11: GEQ (大于等于)

12: GTR (大于)

13: LEQ (小于等于)

四元式格式
四元式格式：(op, arg1, arg2, result)

示例：

text
0000: (PROC_BEGIN ,    main,        _,         _)  ; enter main
0001: (INT       ,        _,        _,         _)  ; allocate stack
0002: (:=        ,        5,        _,       x@L0)  ; x = 5
0003: (JMP       ,        _,        _,       0007)  ; jump to body
测试文件说明
test.txt：基础语法测试

test2.txt：过程调用测试

test3.txt：循环和条件测试

test4.txt：嵌套过程测试

semantic_error.txt：语义错误示例

依赖
Python 3.6+

Flask（可选，用于 Web UI）

作者
shirleyxyz

许可证
MIT


