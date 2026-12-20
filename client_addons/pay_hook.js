// OpenBachelorS PC Simulated Payment Hook (Frida + IL2CPP CallbackPaySuc)
"use strict";

let il2cppCtx = null;

function initIl2CppPayTarget() {
  const ga = Process.findModuleByName("GameAssembly.dll");
  if (!ga) return false;

  const exp = (name, ret, args) => {
    const addr = ga.findExportByName(name);
    return addr ? new NativeFunction(addr, ret, args) : null;
  };

  const domainGet = exp("il2cpp_domain_get", "pointer", []);
  const domainGetAssemblies = exp("il2cpp_domain_get_assemblies", "pointer", ["pointer", "pointer"]);
  const assemblyGetImage = exp("il2cpp_assembly_get_image", "pointer", ["pointer"]);
  const imageGetClassCount = exp("il2cpp_image_get_class_count", "uint32", ["pointer"]);
  const imageGetClass = exp("il2cpp_image_get_class", "pointer", ["pointer", "uint32"]);
  const classGetName = exp("il2cpp_class_get_name", "pointer", ["pointer"]);
  const classGetParent = exp("il2cpp_class_get_parent", "pointer", ["pointer"]);
  const classGetMethodFromName = exp("il2cpp_class_get_method_from_name", "pointer", ["pointer", "pointer", "int"]);
  const classGetFieldFromName = exp("il2cpp_class_get_field_from_name", "pointer", ["pointer", "pointer"]);
  const fieldStaticGetValue = exp("il2cpp_field_static_get_value", "void", ["pointer", "pointer"]);
  const methodGetParamCount = exp("il2cpp_method_get_param_count", "uint8", ["pointer"]);
  const runtimeInvoke = exp("il2cpp_runtime_invoke", "pointer", ["pointer", "pointer", "pointer", "pointer"]);
  const stringNew = exp("il2cpp_string_new", "pointer", ["pointer"]);
  const threadAttach = exp("il2cpp_thread_attach", "pointer", ["pointer"]);

  if (!domainGet || !domainGetAssemblies || !runtimeInvoke || !stringNew) {
    return false;
  }

  const domain = domainGet();
  if (domain.isNull()) return false;

  const sizePtr = Memory.alloc(4);
  const assembliesPtr = domainGetAssemblies(domain, sizePtr);
  const count = sizePtr.readU32();
  if (count === 0 || assembliesPtr.isNull()) return false;

  let u8IfaceCls = null;
  for (let i = 0; i < count; i++) {
    const asm = assembliesPtr.add(i * Process.pointerSize).readPointer();
    if (asm.isNull()) continue;
    const img = assemblyGetImage(asm);
    if (img.isNull()) continue;
    const clsCount = imageGetClassCount(img);
    for (let j = 0; j < clsCount; j++) {
      const cls = imageGetClass(img, j);
      if (cls.isNull()) continue;
      const name = classGetName(cls).readUtf8String();
      if (name === "U8SDKInterface") {
        u8IfaceCls = cls;
        break;
      }
    }
    if (u8IfaceCls) break;
  }

  if (!u8IfaceCls) return false;

  let cbPaySuc = NULL;
  let paramCount = 0;
  for (const pc of [1, 0, -1]) {
    const m = classGetMethodFromName(u8IfaceCls, Memory.allocUtf8String("CallbackPaySuc"), pc);
    if (!m.isNull()) {
      cbPaySuc = m;
      paramCount = methodGetParamCount ? methodGetParamCount(m) : (pc >= 0 ? pc : 0);
      break;
    }
  }

  il2cppCtx = {
    domain,
    u8IfaceCls,
    cbPaySuc,
    paramCount,
    classGetParent,
    classGetMethodFromName,
    classGetFieldFromName,
    fieldStaticGetValue,
    runtimeInvoke,
    stringNew,
    threadAttach,
  };

  send({
    tag: "pay_hook_il2cpp_ready",
    hasCallbackPaySuc: !cbPaySuc.isNull(),
    paramCount,
  });
  return true;
}

function resolveU8InterfaceInstance(ctx) {
  let cls = ctx.u8IfaceCls;
  while (cls && !cls.isNull()) {
    for (const mName of ["get_Instance", "get_instance", "get_Singleton", "GetInstance"]) {
      const m = ctx.classGetMethodFromName(cls, Memory.allocUtf8String(mName), 0);
      if (!m.isNull()) {
        const exc = Memory.alloc(Process.pointerSize);
        exc.writePointer(NULL);
        const inst = ctx.runtimeInvoke(m, NULL, NULL, exc);
        if (exc.readPointer().isNull() && !inst.isNull()) {
          return inst;
        }
      }
    }
    for (const fName of ["_instance", "instance", "m_instance", "s_instance", "_Instance", "Instance"]) {
      const f = ctx.classGetFieldFromName(cls, Memory.allocUtf8String(fName));
      if (!f.isNull()) {
        const out = Memory.alloc(Process.pointerSize);
        out.writePointer(NULL);
        ctx.fieldStaticGetValue(f, out);
        const inst = out.readPointer();
        if (!inst.isNull()) {
          return inst;
        }
      }
    }
    cls = ctx.classGetParent ? ctx.classGetParent(cls) : NULL;
  }
  return NULL;
}

function hookU8SdkDll() {
  const u8 = Process.findModuleByName("U8SDK.dll");
  if (!u8) return false;

  const payAddr = u8.findExportByName("HGU8SDKPay");
  if (payAddr) {
    Interceptor.replace(
      payAddr,
      new NativeCallback(
        (arg0) => {
          let orderId = "";
          let productId = "";
          try {
            const raw = arg0.readUtf8String();
            const parsed = JSON.parse(raw);
            orderId = parsed.orderID || parsed.orderId || "";
            productId = parsed.productId || "";
          } catch (_) {}

          if (il2cppCtx && !il2cppCtx.cbPaySuc.isNull()) {
            try {
              if (il2cppCtx.threadAttach) {
                il2cppCtx.threadAttach(il2cppCtx.domain);
              }
              const inst = resolveU8InterfaceInstance(il2cppCtx);
              if (!inst.isNull()) {
                let argsPtr = NULL;
                if (il2cppCtx.paramCount === 1) {
                  const payload = JSON.stringify({ outTradeNo: orderId });
                  const strPtr = il2cppCtx.stringNew(Memory.allocUtf8String(payload));
                  argsPtr = Memory.alloc(Process.pointerSize);
                  argsPtr.writePointer(strPtr);
                }
                const exc = Memory.alloc(Process.pointerSize);
                exc.writePointer(NULL);
                il2cppCtx.runtimeInvoke(il2cppCtx.cbPaySuc, inst, argsPtr, exc);
                const excVal = exc.readPointer();
                send({
                  tag: "pay_hook_ok",
                  orderID: orderId,
                  productId,
                  hasExc: !excVal.isNull(),
                });
              } else {
                send({ tag: "pay_hook_no_instance", orderID: orderId });
              }
            } catch (err) {
              send({ tag: "pay_hook_invoke_err", err: String(err) });
            }
          } else {
            send({ tag: "pay_hook_not_ready", orderID: orderId });
          }
          return 0;
        },
        "int",
        ["pointer"]
      )
    );
  }

  send({ tag: "u8sdk_hooked", hasPay: Boolean(payAddr) });
  return true;
}

let il2cppDone = false;
let u8Done = false;
let tries = 0;

const timer = setInterval(() => {
  tries++;
  if (!il2cppDone) {
    try {
      il2cppDone = initIl2CppPayTarget();
    } catch (e) {
      send({ tag: "pay_hook_il2cpp_err", err: String(e) });
    }
  }
  if (!u8Done) {
    try {
      u8Done = hookU8SdkDll();
    } catch (e) {
      send({ tag: "pay_hook_u8_err", err: String(e) });
      u8Done = true;
    }
  }
  if ((il2cppDone && u8Done) || tries > 80) {
    clearInterval(timer);
  }
}, 500);
