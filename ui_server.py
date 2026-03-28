# PL/0 编译器 UI 后端（Flask）
# ------------------------------------------------------------
# 说明：
# - /api/compile：词法/语法/前端/语义+IR+优化，并补充【目标代码生成】【内存布局】信息
# - /api/vm_run ：在目标代码基础上进行【虚拟机解释执行】，支持提供 stdin（READ 输入）
# ------------------------------------------------------------

from __future__ import annotations

import builtins
import io
import os
import re
import traceback
from contextlib import contextmanager, redirect_stdout
from typing import Any, Dict, List, Optional, Tuple

from flask import Flask, jsonify, request, send_from_directory

from lexical_analysis import LexicalAnalyzer
from parser_fixed import PL0SyntaxAnalyzer
from pl0_frontend_onepass import PL0OnePassParser, SymbolKind, SymbolEntry, SymbolTable
from semantic_quad_codegen_onepass import PL0SemanticQuadGen, format_quad_listing
from semantic_triple_codegen_onepass import PL0SemanticTripleGen, format_triple_listing
from quad_optimizer import QuadOptimizer, OptimizationMode, build_cfg_quads, build_dfg_quads

# 目标代码生成 + 虚拟机
from target_codegen import (
    TargetCodeGenerator,
    VirtualMachine,
    OpCode,
    format_instruction_listing,
)

HERE = os.path.dirname(os.path.abspath(__file__))
UI_FILE = "pl0_ui.html"

app = Flask(__name__, static_folder=".", static_url_path="")


# CORS：允许 file:// 打开的页面访问本地接口
@app.after_request
def add_cors_headers(resp):
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
    resp.headers["Access-Control-Allow-Methods"] = "GET,POST,OPTIONS"
    return resp


# 首页：直接返回 UI，避免 "Not Found"
@app.route("/", methods=["GET"])
def index():
    ui_path = os.path.join(HERE, UI_FILE)
    if os.path.exists(ui_path):
        return send_from_directory(HERE, UI_FILE)
    return (
        f"未找到 {UI_FILE}。请把 {UI_FILE} 放到 ui_server.py 同目录（{HERE}）后刷新。",
        404,
    )


@app.route("/favicon.ico", methods=["GET"])
def favicon():
    return ("", 204)


# ----------------------------
# 工具：Token 表（尽量贴近 main.py 的输出）
# ----------------------------
def format_tokens_table(tokens: List[Any]) -> str:
    lines: List[str] = []
    lines.append("行号      列号      Token类型       词素            内部码     类别")
    lines.append("-" * 70)
    for t in tokens:
        lexeme = str(getattr(t, "value", ""))
        token_code = str(getattr(t, "token_code", "")) or str(getattr(t, "type", ""))

        line = int(getattr(t, "line", 0))
        col = int(getattr(t, "column", 0))

        try:
            internal_code = str(t.get_internal_code())
        except Exception:
            internal_code = ""
        try:
            category = str(t.get_category())
        except Exception:
            category = ""

        lines.append(
            f"{line:4d} {col:6d}  {token_code:12s} {lexeme:<14s} {internal_code:>8s} {category:>10s}"
        )
    return "\n".join(lines)


# ----------------------------
# 工具：打印"完整符号表"（包含过程作用域）
# - 不改源代码：利用前端在 exit_scope 时保存的 proc_entry._scope
# ----------------------------
def dump_proc_scope(proc_entry: SymbolEntry, base_level: int) -> List[str]:
    scope = getattr(proc_entry, "_scope", {})
    proc_name = getattr(proc_entry, "name", "<proc>")
    lines: List[str] = [f"== Scope level {base_level} (proc {proc_name}) =="]

    for _, e in scope.items():
        ty = getattr(e, "type", None)
        lines.append(
            f"{e.name:12s} kind={e.kind.value:9s} level={e.level} type={str(ty):6s} "
            f"value={e.value} addr={e.addr} params={e.params}"
        )

    for _, e in scope.items():
        if (
            getattr(e, "kind", None) == SymbolKind.PROC
            and hasattr(e, "_scope")
            and isinstance(getattr(e, "_scope"), dict)
        ):
            lines.append("")
            lines.extend(dump_proc_scope(e, base_level=base_level + 1))

    return lines


def dump_symbol_table_full(symtab: SymbolTable) -> str:
    lines: List[str] = []
    for lvl, scope in enumerate(getattr(symtab, "scopes", [])):
        lines.append(f"== Scope level {lvl} ==")
        for _, e in scope.items():
            ty = getattr(e, "type", None)
            lines.append(
                f"{e.name:12s} kind={e.kind.value:9s} level={e.level} type={str(ty):6s} "
                f"value={e.value} addr={e.addr} params={e.params}"
            )

        for _, e in scope.items():
            if (
                getattr(e, "kind", None) == SymbolKind.PROC
                and hasattr(e, "_scope")
                and isinstance(getattr(e, "_scope"), dict)
            ):
                lines.append("")
                lines.extend(dump_proc_scope(e, base_level=lvl + 1))
                lines.append("")
    return "\n".join(lines).strip()


# ----------------------------
# 目标代码 / 内存布局 / VM 执行工具
# ----------------------------
@contextmanager
def patched_input(int_values: List[int]):
    """
    临时替换 builtins.input，按顺序返回 int_values 中的值。
    READ 指令将调用 input()；如果输入不足，抛出 RuntimeError。
    """
    it = iter(int_values)

    def _fake_input(prompt: str = "") -> str:
        try:
            return str(next(it))
        except StopIteration:
            raise RuntimeError("VM 输入不足：READ 需要更多输入")

    old = builtins.input
    builtins.input = _fake_input
    try:
        yield
    finally:
        builtins.input = old


def _parse_stdin_ints(stdin_text: str) -> List[int]:
    if not stdin_text:
        return []
    # 支持空格/换行/逗号分隔
    parts = re.split(r"[,\s]+", stdin_text.strip())
    vals: List[int] = []
    for p in parts:
        if not p:
            continue
        vals.append(int(p))
    return vals


def _build_memory_layout_text(gen: TargetCodeGenerator, code: List[Any]) -> str:
    # 栈空间大小：优先从第一条 INT 指令取
    stack_size = None
    for instr in code:
        try:
            if instr.opcode == OpCode.INT:
                stack_size = int(instr.A)
                break
        except Exception:
            pass

    lines: List[str] = []
    lines.append("== 内存布局信息 ==")
    lines.append(f"指令总数: {len(code)}")
    if stack_size is not None:
        lines.append(f"栈空间大小: {stack_size}")
    lines.append("")

    # 过程入口点（前端根据这一段提取）
    lines.append("过程入口点:")
    if getattr(gen, "proc_entries", None):
        for name, addr in sorted(gen.proc_entries.items(), key=lambda x: x[1]):
            lines.append(f"  {name}: {addr}")
    else:
        lines.append("  (无)")

    lines.append("")
    lines.append("变量地址表:")
    if getattr(gen, "var_addresses", None):
        for var, (lvl, addr) in sorted(gen.var_addresses.items(), key=lambda x: (x[1][0], x[1][1], x[0])):
            lines.append(f"  {var}: L={lvl}, addr={addr}")
    else:
        lines.append("  (无)")

    lines.append("")
    lines.append("跳转映射(四元式索引 -> 指令地址):")
    if getattr(gen, "quad_to_instr", None):
        for qidx, iaddr in sorted(gen.quad_to_instr.items()):
            lines.append(f"  Q{qidx:04d} -> {iaddr:04d}")
    else:
        lines.append("  (无)")

    return "\n".join(lines).rstrip()


def _format_var_addresses(gen: TargetCodeGenerator) -> str:
    if not getattr(gen, "var_addresses", None):
        return "(无变量地址信息)"
    lines = []
    for var, (lvl, addr) in sorted(gen.var_addresses.items(), key=lambda x: (x[1][0], x[1][1], x[0])):
        lines.append(f"{var} -> (L={lvl}, addr={addr})")
    return "\n".join(lines)


def _format_jump_mapping(gen: TargetCodeGenerator) -> str:
    if not getattr(gen, "quad_to_instr", None):
        return "(无跳转映射信息)"
    lines = []
    for qidx, iaddr in sorted(gen.quad_to_instr.items()):
        lines.append(f"Q{qidx:04d} -> {iaddr:04d}")
    return "\n".join(lines)


def _target_codegen(quads: List[Any], symtab: Any) -> Tuple[Dict[str, Any], Optional[str]]:
    """
    返回 (extra, err_msg)
    extra 包含：target_code/memory_layout/var_addresses/jump_mapping/translation_log
    """
    try:
        log_buf = io.StringIO()
        with redirect_stdout(log_buf):
            gen = TargetCodeGenerator(quads, symtab)
            code = gen.generate()
        translation_log = log_buf.getvalue().strip()

        target_code = format_instruction_listing(code)

        # 为兼容前端旧逻辑：在目标代码末尾追加一行（VM 执行时会覆盖）
        target_code_for_ui = target_code

        memory_layout = _build_memory_layout_text(gen, code)
        extra = {
            "target_code": target_code_for_ui,
            "memory_layout": memory_layout,
            "translation_log": translation_log,
            "var_addresses": _format_var_addresses(gen),
            "jump_mapping": _format_jump_mapping(gen),
            "has_read": any(getattr(i, "opcode", None) == OpCode.RED for i in code),
            # 为 VM endpoint 使用
            "_vm_code_obj": code,
        }
        return extra, None
    except Exception as e:
        return {}, f"目标代码生成失败: {e}"


def _vm_execute(code_obj: List[Any], stdin_text: str, max_instructions: int = 500) -> Tuple[Dict[str, Any], Optional[str]]:
    """
    执行 VM，返回 (extra, err_msg)
    extra: vm_output(list), vm_trace(str), vm_instruction_count(int)
    """
    try:
        stdin_vals = _parse_stdin_ints(stdin_text)
        out_buf = io.StringIO()
        with patched_input(stdin_vals), redirect_stdout(out_buf):
            vm = VirtualMachine(code_obj)
            vm.max_instructions = max_instructions
            vm.execute()
        trace = out_buf.getvalue().rstrip()

        # 从 trace 里解析执行指令数（目标代码里会打印“共执行 X 条指令”）
        m = re.search(r"共执行\s+(\d+)\s+条指令", trace)
        instr_count = int(m.group(1)) if m else None

        extra = {
            "vm_output": list(getattr(vm, "output", []) or []),
            "vm_trace": trace,
            "vm_instruction_count": instr_count,
        }
        return extra, None
    except Exception as e:
        tb = traceback.format_exc()
        return {"vm_trace": tb}, f"VM 执行失败: {e}"


# ----------------------------
# API：编译接口（pl0_ui.html 调用）
# ----------------------------
@app.route("/api/compile", methods=["POST", "GET", "OPTIONS"])
def api_compile():
    # 预检请求：避免 405
    if request.method == "OPTIONS":
        return ("", 204)

    # GET：连通性测试/说明
    if request.method == "GET":
        return jsonify(
            ok=True,
            message="Use POST /api/compile with JSON body: {source: '...', optimize_mode: '...'}",
            stages={
                "lex": {"ok": True, "tokens_text": "", "errors": []},
                "syntax": {"ok": True, "trace_text": "", "errors": []},
                "frontend": {"ok": True, "ast_text": "", "symtab_before_text": "", "errors": []},
                "semantic": {
                    "ok": True,
                    "symtab_after_text": "",
                    "quads_text": "",
                    "triples_text": "",
                    "cfg_dot": "",
                    "dfg_dot": "",
                    "opt_log": [],
                    "optimized_quads": "",
                    "optimization_stats": {},
                    "optimization_mode": "none",
                    # 新增：目标代码/内存布局/VM
                    "target_code": "",
                    "memory_layout": "",
                    "translation_log": "",
                    "var_addresses": "",
                    "jump_mapping": "",
                    "vm_output": None,
                    "vm_trace": "",
                    "vm_instruction_count": None,
                    "vm_status": "not_run",
                    "errors": [],
                },
            },
            reserved={
                "optimization": {"available": True},
                "target_codegen": {"available": True},
                "memory_layout": {"available": True},
                "vm": {"available": True},
            },
        )

    payload = request.get_json(silent=True) or {}
    source = payload.get("source", "") or ""
    optimize_mode_str = payload.get("optimize_mode", "none")

    # 统一返回结构（前端依赖 stages.xxx 字段）
    result: Dict[str, Any] = {
        "ok": False,
        "stages": {
            "lex": {"ok": False, "tokens_text": "", "errors": []},
            "syntax": {"ok": False, "trace_text": "", "errors": []},
            "frontend": {"ok": False, "ast_text": "", "symtab_before_text": "", "errors": []},
            "semantic": {
                "ok": False,
                "symtab_after_text": "",
                "quads_text": "",
                "triples_text": "",
                "cfg_dot": "",
                "dfg_dot": "",
                "opt_log": [],
                "optimized_quads": "",
                "optimization_stats": {},
                "optimization_mode": optimize_mode_str,
                # 新增：目标代码/内存布局/VM
                "target_code": "",
                "memory_layout": "",
                "translation_log": "",
                "var_addresses": "",
                "jump_mapping": "",
                "vm_output": None,
                "vm_trace": "",
                "vm_instruction_count": None,
                "vm_status": "not_run",
                "errors": [],
            },
        },
        "reserved": {
            "optimization": {"available": True},
            "target_codegen": {"available": True},
            "memory_layout": {"available": True},
            "vm": {"available": True},
        },
    }

    try:
        #  1) 词法
        lexer = LexicalAnalyzer(source)
        tokens = lexer.analyze()
        result["stages"]["lex"]["tokens_text"] = format_tokens_table(tokens)

        if getattr(lexer, "has_errors", None) and lexer.has_errors():
            errs = []
            if hasattr(lexer, "get_errors"):
                errs = [str(e) for e in lexer.get_errors()]
            else:
                errs = [str(e) for e in getattr(lexer, "errors", [])]
            result["stages"]["lex"]["errors"] = errs
            result["stages"]["lex"]["ok"] = False
            return jsonify(result)

        result["stages"]["lex"]["ok"] = True

        #  2) 语法
        syntax = PL0SyntaxAnalyzer(tokens)
        buf = io.StringIO()
        with redirect_stdout(buf):
            syntax.parse()

        syn_trace = buf.getvalue().strip()

        syn_errs = [str(e) for e in getattr(syntax, "errors", [])] if hasattr(syntax, "errors") else []

        result["stages"]["syntax"]["trace_text"] = syn_trace or ""

        if syn_errs:
            result["stages"]["syntax"]["errors"] = syn_errs
            result["stages"]["syntax"]["ok"] = False
        else:
            result["stages"]["syntax"]["ok"] = True
            if result["stages"]["syntax"]["trace_text"]:
                result["stages"]["syntax"]["trace_text"] += "\n[OK] Syntax passed"
            else:
                result["stages"]["syntax"]["trace_text"] = "[OK] Syntax passed"

        #  3) 一趟前端（AST + 符号表）
        frontend = PL0OnePassParser(tokens)
        ast_root, symtab0, fe_errors = frontend.parse()

        if ast_root is not None:
            try:
                result["stages"]["frontend"]["ast_text"] = ast_root.pretty()
            except Exception:
                result["stages"]["frontend"]["ast_text"] = str(ast_root)

        if symtab0 is not None:
            result["stages"]["frontend"]["symtab_before_text"] = dump_symbol_table_full(symtab0)

        if fe_errors:
            result["stages"]["frontend"]["errors"] = [str(e) for e in fe_errors]
            result["stages"]["frontend"]["ok"] = False
        else:
            result["stages"]["frontend"]["ok"] = True

        #  4) 语义 + IR（四元式 + 三元式） + 优化 +（新增）目标代码/内存布局
        if symtab0 is None:
            result["stages"]["semantic"]["errors"] = ["Frontend did not produce symbol table."]
            result["stages"]["semantic"]["ok"] = False
        else:
            # 重新跑一次前端，分别得到两份独立符号表给 Quad/Triple 使用
            frontend_q = PL0OnePassParser(tokens)
            _, symtab_q, feq = frontend_q.parse()

            frontend_t = PL0OnePassParser(tokens)
            _, symtab_t, fet = frontend_t.parse()

            sem_errors: List[str] = []

            #  四元式
            quads_text = ""
            optimized_quads_text = ""
            opt_log_list: List[str] = []
            optimization_stats: Dict[str, Any] = {}
            symtab_after_text = ""

            quads_for_codegen: Optional[List[Any]] = None
            symtab_for_codegen: Any = None

            if symtab_q is not None and not feq:
                try:
                    sem_q = PL0SemanticQuadGen(tokens, symtab_q)
                    quads, symtab2_q, errs_q, cfg_q, dfg_q = sem_q.compile()
                    if errs_q:
                        sem_errors.extend([str(e) for e in errs_q])

                    # 获取原始四元式文本
                    quads_text = format_quad_listing(quads)

                    # 应用优化器
                    try:
                        opt_mode_map = {
                            "none": OptimizationMode.NONE,
                            "local": OptimizationMode.LOCAL,
                            "global": OptimizationMode.GLOBAL,
                            "loop": OptimizationMode.LOOP,
                            "all": OptimizationMode.ALL,
                        }
                        opt_mode = opt_mode_map.get(optimize_mode_str, OptimizationMode.NONE)

                        # 关键修复：基于四元式重新构建 CFG/DFG（确保类型一致）
                        cfg_for_optimizer = build_cfg_quads(quads)
                        dfg_for_optimizer = build_dfg_quads(quads, cfg_for_optimizer)

                        optimizer = QuadOptimizer(quads, cfg_for_optimizer, dfg_for_optimizer, mode=opt_mode)
                        optimized_quads, new_cfg, new_dfg = optimizer.optimize()

                        optimized_quads_text = format_quad_listing(optimized_quads)

                        opt_log_list = optimizer.optimization_log
                        optimization_stats = {
                            "optimized_count": optimizer.optimized_count,
                            "original_count": len(quads),
                            "final_count": len(optimized_quads),
                        }

                        cfg_q = new_cfg
                        dfg_q = new_dfg

                        # 用优化后四元式做后续目标代码生成
                        quads_for_codegen = optimized_quads
                    except Exception as opt_err:
                        optimized_quads_text = quads_text
                        opt_log_list = [f"优化器错误: {str(opt_err)}"]
                        optimization_stats = {"optimized_count": 0, "original_count": len(quads), "final_count": len(quads)}
                        traceback.print_exc()

                        quads_for_codegen = quads  # 回退

                    # CFG/DFG（DOT）
                    try:
                        result["stages"]["semantic"]["cfg_dot"] = cfg_q.to_dot() if cfg_q else ""
                    except Exception:
                        result["stages"]["semantic"]["cfg_dot"] = ""
                    try:
                        result["stages"]["semantic"]["dfg_dot"] = dfg_q.to_dot() if dfg_q else ""
                    except Exception:
                        result["stages"]["semantic"]["dfg_dot"] = ""

                    symtab_for_codegen = symtab2_q or symtab_q
                    symtab_after_text = dump_symbol_table_full(symtab_for_codegen)

                except Exception as quad_err:
                    sem_errors.append(f"[Quad] 四元式生成错误: {str(quad_err)}")
                    traceback.print_exc()
            else:
                sem_errors.append("[Quad] 前端未生成符号表或存在前端错误")

            #  三元式
            triples_text = ""
            if symtab_t is not None and not fet:
                try:
                    sem_t = PL0SemanticTripleGen(tokens, symtab_t)
                    triples, _, errs_t, _, _ = sem_t.compile()
                    if errs_t:
                        sem_errors.extend([str(e) for e in errs_t])
                    triples_text = format_triple_listing(triples)
                except Exception as triple_err:
                    sem_errors.append(f"[Triple] 三元式生成错误: {str(triple_err)}")
                    traceback.print_exc()
            else:
                sem_errors.append("[Triple] 前端未生成符号表或存在前端错误")

            # 去重错误信息
            if sem_errors:
                sem_errors = list(dict.fromkeys(sem_errors))

            # 填充 IR/优化结果
            result["stages"]["semantic"]["quads_text"] = quads_text
            result["stages"]["semantic"]["optimized_quads"] = optimized_quads_text
            result["stages"]["semantic"]["opt_log"] = opt_log_list
            result["stages"]["semantic"]["optimization_stats"] = optimization_stats
            result["stages"]["semantic"]["optimization_mode"] = optimize_mode_str
            result["stages"]["semantic"]["triples_text"] = triples_text
            result["stages"]["semantic"]["symtab_after_text"] = symtab_after_text or dump_symbol_table_full(symtab0)

            # 目标代码生成（仅当语义无错误且四元式可用）
            if not sem_errors and quads_for_codegen is not None and symtab_for_codegen is not None:
                extra, err = _target_codegen(quads_for_codegen, symtab_for_codegen)
                if err:
                    # 目标代码生成失败不影响语义 ok，但会在 errors 中提示
                    result["stages"]["semantic"]["errors"] = [err]
                else:
                    # 写入输出
                    for k in ["target_code", "memory_layout", "translation_log", "var_addresses", "jump_mapping"]:
                        result["stages"]["semantic"][k] = extra.get(k, "")

                    # 编译阶段是否自动执行 VM：
                    # - 若目标代码含 READ，则需要用户提供输入（在 /api/vm_run 执行）
                    code_obj = extra.get("_vm_code_obj")
                    has_read = bool(extra.get("has_read"))
                    if has_read:
                        result["stages"]["semantic"]["vm_status"] = "needs_input"
                    else:
                        # 没有 READ 时，尝试直接执行一次，给出输出/日志（非阻塞）
                        if code_obj:
                            vm_extra, vm_err = _vm_execute(code_obj, stdin_text="", max_instructions=500)
                            if vm_err:
                                result["stages"]["semantic"]["vm_status"] = "error"
                                # 不把 traceback 作为 errors（避免污染语义错误区），放进 vm_trace 里
                                result["stages"]["semantic"]["vm_trace"] = vm_extra.get("vm_trace", "")
                            else:
                                result["stages"]["semantic"]["vm_status"] = "ok"
                                result["stages"]["semantic"]["vm_output"] = vm_extra.get("vm_output")
                                result["stages"]["semantic"]["vm_trace"] = vm_extra.get("vm_trace", "")
                                result["stages"]["semantic"]["vm_instruction_count"] = vm_extra.get("vm_instruction_count")
                                # 兼容旧前端：在 target_code 最后追加 “程序输出: [...]”
                                out_list = vm_extra.get("vm_output") or []
                                if out_list:
                                    result["stages"]["semantic"]["target_code"] = (
                                        result["stages"]["semantic"]["target_code"].rstrip()
                                        + "\n; 程序输出: "
                                        + str(out_list)
                                    )
            else:
                # 语义阶段有错：不生成目标代码
                pass

            # semantic ok
            if sem_errors:
                result["stages"]["semantic"]["errors"] = sem_errors
                result["stages"]["semantic"]["ok"] = False
            else:
                result["stages"]["semantic"]["ok"] = True

        # overall ok：所有阶段都 ok 才算
        s = result["stages"]
        result["ok"] = bool(s["lex"]["ok"] and s["syntax"]["ok"] and s["frontend"]["ok"] and s["semantic"]["ok"])
        return jsonify(result)

    except Exception as e:
        tb = traceback.format_exc()
        result["stages"]["semantic"]["errors"] = [str(e), tb]
        result["stages"]["semantic"]["ok"] = False
        result["ok"] = False
        return jsonify(result)


# ----------------------------
# API：VM 解释执行（可带 stdin 输入）
# ----------------------------
@app.route("/api/vm_run", methods=["POST", "OPTIONS"])
def api_vm_run():
    if request.method == "OPTIONS":
        return ("", 204)

    payload = request.get_json(silent=True) or {}
    source = payload.get("source", "") or ""
    optimize_mode_str = payload.get("optimize_mode", "none")
    stdin_text = payload.get("stdin", "") or ""
    max_instructions = int(payload.get("max_instructions", 500) or 500)

    # 复用 /api/compile 的主流程，但只返回 VM 相关字段（更轻量的返回）
    out: Dict[str, Any] = {
        "ok": False,
        "errors": [],
        "target_code": "",
        "memory_layout": "",
        "translation_log": "",
        "var_addresses": "",
        "jump_mapping": "",
        "vm_output": None,
        "vm_trace": "",
        "vm_instruction_count": None,
        "vm_status": "not_run",
    }

    try:
        # 1) lex
        lexer = LexicalAnalyzer(source)
        tokens = lexer.analyze()
        if getattr(lexer, "has_errors", None) and lexer.has_errors():
            errs = [str(e) for e in (lexer.get_errors() if hasattr(lexer, "get_errors") else getattr(lexer, "errors", []))]
            out["errors"] = errs
            return jsonify(out)

        # 2) syntax
        syntax = PL0SyntaxAnalyzer(tokens)
        _buf = io.StringIO()
        with redirect_stdout(_buf):
            syntax.parse()
        syn_errs = [str(e) for e in getattr(syntax, "errors", [])] if hasattr(syntax, "errors") else []
        if syn_errs:
            out["errors"] = syn_errs
            return jsonify(out)

        # 3) frontend
        frontend_q = PL0OnePassParser(tokens)
        _, symtab_q, feq = frontend_q.parse()
        if feq or symtab_q is None:
            out["errors"] = [str(e) for e in (feq or ["前端构建符号表失败"])]
            return jsonify(out)

        # 4) semantic + quads
        sem_q = PL0SemanticQuadGen(tokens, symtab_q)
        quads, symtab2_q, errs_q, _, _ = sem_q.compile()
        if errs_q:
            out["errors"] = [str(e) for e in errs_q]
            return jsonify(out)

        # optimize (同 /api/compile)
        opt_mode_map = {
            "none": OptimizationMode.NONE,
            "local": OptimizationMode.LOCAL,
            "global": OptimizationMode.GLOBAL,
            "loop": OptimizationMode.LOOP,
            "all": OptimizationMode.ALL,
        }
        opt_mode = opt_mode_map.get(optimize_mode_str, OptimizationMode.NONE)
        try:
            cfg_for_optimizer = build_cfg_quads(quads)
            dfg_for_optimizer = build_dfg_quads(quads, cfg_for_optimizer)
            optimizer = QuadOptimizer(quads, cfg_for_optimizer, dfg_for_optimizer, mode=opt_mode)
            optimized_quads, _, _ = optimizer.optimize()
            quads_for_codegen = optimized_quads
        except Exception:
            quads_for_codegen = quads

        # 5) codegen
        extra, err = _target_codegen(quads_for_codegen, symtab2_q or symtab_q)
        if err:
            out["errors"] = [err]
            return jsonify(out)

        for k in ["target_code", "memory_layout", "translation_log", "var_addresses", "jump_mapping"]:
            out[k] = extra.get(k, "")

        code_obj = extra.get("_vm_code_obj")
        if not code_obj:
            out["errors"] = ["VM 内部错误：未获得可执行指令序列"]
            return jsonify(out)

        # 6) vm execute with stdin
        vm_extra, vm_err = _vm_execute(code_obj, stdin_text=stdin_text, max_instructions=max_instructions)
        if vm_err:
            out["vm_status"] = "error"
            out["vm_trace"] = vm_extra.get("vm_trace", "")
            out["errors"] = [vm_err]
            return jsonify(out)

        out["vm_status"] = "ok"
        out["vm_output"] = vm_extra.get("vm_output")
        out["vm_trace"] = vm_extra.get("vm_trace", "")
        out["vm_instruction_count"] = vm_extra.get("vm_instruction_count")
        out["ok"] = True
        return jsonify(out)

    except Exception as e:
        out["errors"] = [str(e), traceback.format_exc()]
        return jsonify(out)


def main():
    print("==")
    print("  PL/0 Compiler UI Backend Server Started ")
    print("  URL : http://127.0.0.1:5000")
    print("  Open UI: http://127.0.0.1:5000/")
    print("  API   : POST /api/compile")
    print("  VM API: POST /api/vm_run")
    print("  Optimization modes: none, local, global, loop, all")
    print("==")
    app.run(host="127.0.0.1", port=5000, debug=True)


if __name__ == "__main__":
    main()
