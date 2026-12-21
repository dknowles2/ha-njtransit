// \0rolldown/runtime.js
var e = Object.defineProperty, t = (e, t, n) => () => {
	if (n) throw n[0];
	try {
		return e && (t = e(e = 0)), t;
	} catch (e) {
		throw n = [e], e;
	}
}, n = (t, n) => {
	let r = Object.setPrototypeOf({}, null);
	for (var i in t) e(r, i, {
		get: t[i],
		enumerable: !0
	});
	return n & 1 || e(r, Symbol.toStringTag, { value: "Module" }), n & 2 ? r : Object.preventExtensions(r);
}, r, i, a, o, s, c, l, u, d, ee = t((() => {
	r = globalThis, i = r.ShadowRoot && (r.ShadyCSS === void 0 || r.ShadyCSS.nativeShadow) && "adoptedStyleSheets" in Document.prototype && "replace" in CSSStyleSheet.prototype, a = Symbol(), o = /* @__PURE__ */ new WeakMap(), s = class {
		constructor(e, t, n) {
			if (this._$cssResult$ = !0, n !== a) throw Error("CSSResult is not constructable. Use `unsafeCSS` or `css` instead.");
			this.cssText = e, this.t = t;
		}
		get styleSheet() {
			let e = this.o, t = this.t;
			if (i && e === void 0) {
				let n = t !== void 0 && t.length === 1;
				n && (e = o.get(t)), e === void 0 && ((this.o = e = new CSSStyleSheet()).replaceSync(this.cssText), n && o.set(t, e));
			}
			return e;
		}
		toString() {
			return this.cssText;
		}
	}, c = (e) => new s(typeof e == "string" ? e : e + "", void 0, a), l = (e, ...t) => {
		let n = e.length === 1 ? e[0] : t.reduce((t, n, r) => t + ((e) => {
			if (!0 === e._$cssResult$) return e.cssText;
			if (typeof e == "number") return e;
			throw Error("Value passed to 'css' function must be a 'css' function result: " + e + ". Use 'unsafeCSS' to pass non-literal values, but take care to ensure page security.");
		})(n) + e[r + 1], e[0]);
		return new s(n, e, a);
	}, u = (e, t) => {
		if (i) e.adoptedStyleSheets = t.map((e) => e instanceof CSSStyleSheet ? e : e.styleSheet);
		else for (let n of t) {
			let t = document.createElement("style"), i = r.litNonce;
			i !== void 0 && t.setAttribute("nonce", i), t.textContent = n.cssText, e.appendChild(t);
		}
	}, d = i ? (e) => e : (e) => e instanceof CSSStyleSheet ? ((e) => {
		let t = "";
		for (let n of e.cssRules) t += n.cssText;
		return c(t);
	})(e) : e;
})), te, ne, re, ie, ae, oe, f, se, ce, le, p, m, h, ue, g, _ = t((() => {
	ee(), {is: te, defineProperty: ne, getOwnPropertyDescriptor: re, getOwnPropertyNames: ie, getOwnPropertySymbols: ae, getPrototypeOf: oe} = Object, f = globalThis, se = f.trustedTypes, ce = se ? se.emptyScript : "", le = f.reactiveElementPolyfillSupport, p = (e, t) => e, m = {
		toAttribute(e, t) {
			switch (t) {
				case Boolean:
					e = e ? ce : null;
					break;
				case Object:
				case Array: e = e == null ? e : JSON.stringify(e);
			}
			return e;
		},
		fromAttribute(e, t) {
			let n = e;
			switch (t) {
				case Boolean:
					n = e !== null;
					break;
				case Number:
					n = e === null ? null : Number(e);
					break;
				case Object:
				case Array: try {
					n = JSON.parse(e);
				} catch {
					n = null;
				}
			}
			return n;
		}
	}, h = (e, t) => !te(e, t), ue = {
		attribute: !0,
		type: String,
		converter: m,
		reflect: !1,
		useDefault: !1,
		hasChanged: h
	}, Symbol.metadata ??= Symbol("metadata"), f.litPropertyMetadata ??= /* @__PURE__ */ new WeakMap(), g = class extends HTMLElement {
		static addInitializer(e) {
			this._$Ei(), (this.l ??= []).push(e);
		}
		static get observedAttributes() {
			return this.finalize(), this._$Eh && [...this._$Eh.keys()];
		}
		static createProperty(e, t = ue) {
			if (t.state && (t.attribute = !1), this._$Ei(), this.prototype.hasOwnProperty(e) && ((t = Object.create(t)).wrapped = !0), this.elementProperties.set(e, t), !t.noAccessor) {
				let n = Symbol(), r = this.getPropertyDescriptor(e, n, t);
				r !== void 0 && ne(this.prototype, e, r);
			}
		}
		static getPropertyDescriptor(e, t, n) {
			let { get: r, set: i } = re(this.prototype, e) ?? {
				get() {
					return this[t];
				},
				set(e) {
					this[t] = e;
				}
			};
			return {
				get: r,
				set(t) {
					let a = r?.call(this);
					i?.call(this, t), this.requestUpdate(e, a, n);
				},
				configurable: !0,
				enumerable: !0
			};
		}
		static getPropertyOptions(e) {
			return this.elementProperties.get(e) ?? ue;
		}
		static _$Ei() {
			if (this.hasOwnProperty(p("elementProperties"))) return;
			let e = oe(this);
			e.finalize(), e.l !== void 0 && (this.l = [...e.l]), this.elementProperties = new Map(e.elementProperties);
		}
		static finalize() {
			if (this.hasOwnProperty(p("finalized"))) return;
			if (this.finalized = !0, this._$Ei(), this.hasOwnProperty(p("properties"))) {
				let e = this.properties, t = [...ie(e), ...ae(e)];
				for (let n of t) this.createProperty(n, e[n]);
			}
			let e = this[Symbol.metadata];
			if (e !== null) {
				let t = litPropertyMetadata.get(e);
				if (t !== void 0) for (let [e, n] of t) this.elementProperties.set(e, n);
			}
			this._$Eh = /* @__PURE__ */ new Map();
			for (let [e, t] of this.elementProperties) {
				let n = this._$Eu(e, t);
				n !== void 0 && this._$Eh.set(n, e);
			}
			this.elementStyles = this.finalizeStyles(this.styles);
		}
		static finalizeStyles(e) {
			let t = [];
			if (Array.isArray(e)) {
				let n = new Set(e.flat(1 / 0).reverse());
				for (let e of n) t.unshift(d(e));
			} else e !== void 0 && t.push(d(e));
			return t;
		}
		static _$Eu(e, t) {
			let n = t.attribute;
			return !1 === n ? void 0 : typeof n == "string" ? n : typeof e == "string" ? e.toLowerCase() : void 0;
		}
		constructor() {
			super(), this._$Ep = void 0, this.isUpdatePending = !1, this.hasUpdated = !1, this._$Em = null, this._$Ev();
		}
		_$Ev() {
			this._$ES = new Promise((e) => this.enableUpdating = e), this._$AL = /* @__PURE__ */ new Map(), this._$E_(), this.requestUpdate(), this.constructor.l?.forEach((e) => e(this));
		}
		addController(e) {
			(this._$EO ??= /* @__PURE__ */ new Set()).add(e), this.renderRoot !== void 0 && this.isConnected && e.hostConnected?.();
		}
		removeController(e) {
			this._$EO?.delete(e);
		}
		_$E_() {
			let e = /* @__PURE__ */ new Map(), t = this.constructor.elementProperties;
			for (let n of t.keys()) this.hasOwnProperty(n) && (e.set(n, this[n]), delete this[n]);
			e.size > 0 && (this._$Ep = e);
		}
		createRenderRoot() {
			let e = this.shadowRoot ?? this.attachShadow(this.constructor.shadowRootOptions);
			return u(e, this.constructor.elementStyles), e;
		}
		connectedCallback() {
			this.renderRoot ??= this.createRenderRoot(), this.enableUpdating(!0), this._$EO?.forEach((e) => e.hostConnected?.());
		}
		enableUpdating(e) {}
		disconnectedCallback() {
			this._$EO?.forEach((e) => e.hostDisconnected?.());
		}
		attributeChangedCallback(e, t, n) {
			this._$AK(e, n);
		}
		_$ET(e, t) {
			let n = this.constructor.elementProperties.get(e), r = this.constructor._$Eu(e, n);
			if (r !== void 0 && !0 === n.reflect) {
				let i = (n.converter?.toAttribute === void 0 ? m : n.converter).toAttribute(t, n.type);
				this._$Em = e, i == null ? this.removeAttribute(r) : this.setAttribute(r, i), this._$Em = null;
			}
		}
		_$AK(e, t) {
			let n = this.constructor, r = n._$Eh.get(e);
			if (r !== void 0 && this._$Em !== r) {
				let e = n.getPropertyOptions(r), i = typeof e.converter == "function" ? { fromAttribute: e.converter } : e.converter?.fromAttribute === void 0 ? m : e.converter;
				this._$Em = r;
				let a = i.fromAttribute(t, e.type);
				this[r] = a ?? this._$Ej?.get(r) ?? a, this._$Em = null;
			}
		}
		requestUpdate(e, t, n, r = !1, i) {
			if (e !== void 0) {
				let a = this.constructor;
				if (!1 === r && (i = this[e]), n ??= a.getPropertyOptions(e), !((n.hasChanged ?? h)(i, t) || n.useDefault && n.reflect && i === this._$Ej?.get(e) && !this.hasAttribute(a._$Eu(e, n)))) return;
				this.C(e, t, n);
			}
			!1 === this.isUpdatePending && (this._$ES = this._$EP());
		}
		C(e, t, { useDefault: n, reflect: r, wrapped: i }, a) {
			n && !(this._$Ej ??= /* @__PURE__ */ new Map()).has(e) && (this._$Ej.set(e, a ?? t ?? this[e]), !0 !== i || a !== void 0) || (this._$AL.has(e) || (this.hasUpdated || n || (t = void 0), this._$AL.set(e, t)), !0 === r && this._$Em !== e && (this._$Eq ??= /* @__PURE__ */ new Set()).add(e));
		}
		async _$EP() {
			this.isUpdatePending = !0;
			try {
				await this._$ES;
			} catch (e) {
				Promise.reject(e);
			}
			let e = this.scheduleUpdate();
			return e != null && await e, !this.isUpdatePending;
		}
		scheduleUpdate() {
			return this.performUpdate();
		}
		performUpdate() {
			if (!this.isUpdatePending) return;
			if (!this.hasUpdated) {
				if (this.renderRoot ??= this.createRenderRoot(), this._$Ep) {
					for (let [e, t] of this._$Ep) this[e] = t;
					this._$Ep = void 0;
				}
				let e = this.constructor.elementProperties;
				if (e.size > 0) for (let [t, n] of e) {
					let { wrapped: e } = n, r = this[t];
					!0 !== e || this._$AL.has(t) || r === void 0 || this.C(t, void 0, n, r);
				}
			}
			let e = !1, t = this._$AL;
			try {
				e = this.shouldUpdate(t), e ? (this.willUpdate(t), this._$EO?.forEach((e) => e.hostUpdate?.()), this.update(t)) : this._$EM();
			} catch (t) {
				throw e = !1, this._$EM(), t;
			}
			e && this._$AE(t);
		}
		willUpdate(e) {}
		_$AE(e) {
			this._$EO?.forEach((e) => e.hostUpdated?.()), this.hasUpdated || (this.hasUpdated = !0, this.firstUpdated(e)), this.updated(e);
		}
		_$EM() {
			this._$AL = /* @__PURE__ */ new Map(), this.isUpdatePending = !1;
		}
		get updateComplete() {
			return this.getUpdateComplete();
		}
		getUpdateComplete() {
			return this._$ES;
		}
		shouldUpdate(e) {
			return !0;
		}
		update(e) {
			this._$Eq &&= this._$Eq.forEach((e) => this._$ET(e, this[e])), this._$EM();
		}
		updated(e) {}
		firstUpdated(e) {}
	}, g.elementStyles = [], g.shadowRootOptions = { mode: "open" }, g[p("elementProperties")] = /* @__PURE__ */ new Map(), g[p("finalized")] = /* @__PURE__ */ new Map(), le?.({ ReactiveElement: g }), (f.reactiveElementVersions ??= []).push("2.1.2");
}));
// node_modules/lit-html/lit-html.js
function de(e, t) {
	if (!O(e) || !e.hasOwnProperty("raw")) throw Error("invalid template strings array");
	return x === void 0 ? t : x.createHTML(t);
}
function v(e, t, n = e, r) {
	if (t === R) return t;
	let i = r === void 0 ? n._$Cl : n._$Co?.[r], a = D(t) ? void 0 : t._$litDirective$;
	return i?.constructor !== a && (i?._$AO?.(!1), a === void 0 ? i = void 0 : (i = new a(e), i._$AT(e, n, r)), r === void 0 ? n._$Cl = i : (n._$Co ??= [])[r] = i), i !== void 0 && (t = v(e, i._$AS(e, t.values), i, r)), t;
}
var y, fe, b, x, S, C, w, pe, T, E, D, O, me, k, A, he, j, M, N, P, F, I, L, R, z, ge, B, _e, V, ve, H, U, ye, be, xe, Se, Ce, W = t((() => {
	y = globalThis, fe = (e) => e, b = y.trustedTypes, x = b ? b.createPolicy("lit-html", { createHTML: (e) => e }) : void 0, S = "$lit$", C = `lit$${Math.random().toFixed(9).slice(2)}$`, w = "?" + C, pe = `<${w}>`, T = document, E = () => T.createComment(""), D = (e) => e === null || typeof e != "object" && typeof e != "function", O = Array.isArray, me = (e) => O(e) || typeof e?.[Symbol.iterator] == "function", k = "[ 	\n\f\r]", A = /<(?:(!--|\/[^a-zA-Z])|(\/?[a-zA-Z][^>\s]*)|(\/?$))/g, he = /-->/g, j = />/g, M = RegExp(`>|${k}(?:([^\\s"'>=/]+)(${k}*=${k}*(?:[^ 	
\r"'\`<>=]|("|')|))|$)`, "g"), N = /'/g, P = /"/g, F = /^(?:script|style|textarea|title)$/i, I = (e) => (t, ...n) => ({
		_$litType$: e,
		strings: t,
		values: n
	}), L = I(1), I(2), I(3), R = Symbol.for("lit-noChange"), z = Symbol.for("lit-nothing"), ge = /* @__PURE__ */ new WeakMap(), B = T.createTreeWalker(T, 129), _e = (e, t) => {
		let n = e.length - 1, r = [], i, a = t === 2 ? "<svg>" : t === 3 ? "<math>" : "", o = A;
		for (let t = 0; t < n; t++) {
			let n = e[t], s, c, l = -1, u = 0;
			for (; u < n.length && (o.lastIndex = u, c = o.exec(n), c !== null);) u = o.lastIndex, o === A ? c[1] === "!--" ? o = he : c[1] === void 0 ? c[2] === void 0 ? c[3] !== void 0 && (o = M) : (F.test(c[2]) && (i = RegExp("</" + c[2], "g")), o = M) : o = j : o === M ? c[0] === ">" ? (o = i ?? A, l = -1) : c[1] === void 0 ? l = -2 : (l = o.lastIndex - c[2].length, s = c[1], o = c[3] === void 0 ? M : c[3] === "\"" ? P : N) : o === P || o === N ? o = M : o === he || o === j ? o = A : (o = M, i = void 0);
			let d = o === M && e[t + 1].startsWith("/>") ? " " : "";
			a += o === A ? n + pe : l >= 0 ? (r.push(s), n.slice(0, l) + S + n.slice(l) + C + d) : n + C + (l === -2 ? t : d);
		}
		return [de(e, a + (e[n] || "<?>") + (t === 2 ? "</svg>" : t === 3 ? "</math>" : "")), r];
	}, V = class e {
		constructor({ strings: t, _$litType$: n }, r) {
			let i;
			this.parts = [];
			let a = 0, o = 0, s = t.length - 1, c = this.parts, [l, u] = _e(t, n);
			if (this.el = e.createElement(l, r), B.currentNode = this.el.content, n === 2 || n === 3) {
				let e = this.el.content.firstChild;
				e.replaceWith(...e.childNodes);
			}
			for (; (i = B.nextNode()) !== null && c.length < s;) {
				if (i.nodeType === 1) {
					if (i.hasAttributes()) for (let e of i.getAttributeNames()) if (e.endsWith(S)) {
						let t = u[o++], n = i.getAttribute(e).split(C), r = /([.?@])?(.*)/.exec(t);
						c.push({
							type: 1,
							index: a,
							name: r[2],
							strings: n,
							ctor: r[1] === "." ? ye : r[1] === "?" ? be : r[1] === "@" ? xe : U
						}), i.removeAttribute(e);
					} else e.startsWith(C) && (c.push({
						type: 6,
						index: a
					}), i.removeAttribute(e));
					if (F.test(i.tagName)) {
						let e = i.textContent.split(C), t = e.length - 1;
						if (t > 0) {
							i.textContent = b ? b.emptyScript : "";
							for (let n = 0; n < t; n++) i.append(e[n], E()), B.nextNode(), c.push({
								type: 2,
								index: ++a
							});
							i.append(e[t], E());
						}
					}
				} else if (i.nodeType === 8) {
					if (i.data === w) c.push({
						type: 2,
						index: a
					});
					else {
						let e = -1;
						for (; (e = i.data.indexOf(C, e + 1)) !== -1;) c.push({
							type: 7,
							index: a
						}), e += C.length - 1;
					}
				}
				a++;
			}
		}
		static createElement(e, t) {
			let n = T.createElement("template");
			return n.innerHTML = e, n;
		}
	}, ve = class {
		constructor(e, t) {
			this._$AV = [], this._$AN = void 0, this._$AD = e, this._$AM = t;
		}
		get parentNode() {
			return this._$AM.parentNode;
		}
		get _$AU() {
			return this._$AM._$AU;
		}
		u(e) {
			let { el: { content: t }, parts: n } = this._$AD, r = (e?.creationScope ?? T).importNode(t, !0);
			B.currentNode = r;
			let i = B.nextNode(), a = 0, o = 0, s = n[0];
			for (; s !== void 0;) {
				if (a === s.index) {
					let t;
					s.type === 2 ? t = new H(i, i.nextSibling, this, e) : s.type === 1 ? t = new s.ctor(i, s.name, s.strings, this, e) : s.type === 6 && (t = new Se(i, this, e)), this._$AV.push(t), s = n[++o];
				}
				a !== s?.index && (i = B.nextNode(), a++);
			}
			return B.currentNode = T, r;
		}
		p(e) {
			let t = 0;
			for (let n of this._$AV) n !== void 0 && (n.strings === void 0 ? n._$AI(e[t]) : (n._$AI(e, n, t), t += n.strings.length - 2)), t++;
		}
	}, H = class e {
		get _$AU() {
			return this._$AM?._$AU ?? this._$Cv;
		}
		constructor(e, t, n, r) {
			this.type = 2, this._$AH = z, this._$AN = void 0, this._$AA = e, this._$AB = t, this._$AM = n, this.options = r, this._$Cv = r?.isConnected ?? !0;
		}
		get parentNode() {
			let e = this._$AA.parentNode, t = this._$AM;
			return t !== void 0 && e?.nodeType === 11 && (e = t.parentNode), e;
		}
		get startNode() {
			return this._$AA;
		}
		get endNode() {
			return this._$AB;
		}
		_$AI(e, t = this) {
			e = v(this, e, t), D(e) ? e === z || e == null || e === "" ? (this._$AH !== z && this._$AR(), this._$AH = z) : e !== this._$AH && e !== R && this._(e) : e._$litType$ === void 0 ? e.nodeType === void 0 ? me(e) ? this.k(e) : this._(e) : this.T(e) : this.$(e);
		}
		O(e) {
			return this._$AA.parentNode.insertBefore(e, this._$AB);
		}
		T(e) {
			this._$AH !== e && (this._$AR(), this._$AH = this.O(e));
		}
		_(e) {
			this._$AH !== z && D(this._$AH) ? this._$AA.nextSibling.data = e : this.T(T.createTextNode(e)), this._$AH = e;
		}
		$(e) {
			let { values: t, _$litType$: n } = e, r = typeof n == "number" ? this._$AC(e) : (n.el === void 0 && (n.el = V.createElement(de(n.h, n.h[0]), this.options)), n);
			if (this._$AH?._$AD === r) this._$AH.p(t);
			else {
				let e = new ve(r, this), n = e.u(this.options);
				e.p(t), this.T(n), this._$AH = e;
			}
		}
		_$AC(e) {
			let t = ge.get(e.strings);
			return t === void 0 && ge.set(e.strings, t = new V(e)), t;
		}
		k(t) {
			O(this._$AH) || (this._$AH = [], this._$AR());
			let n = this._$AH, r, i = 0;
			for (let a of t) i === n.length ? n.push(r = new e(this.O(E()), this.O(E()), this, this.options)) : r = n[i], r._$AI(a), i++;
			i < n.length && (this._$AR(r && r._$AB.nextSibling, i), n.length = i);
		}
		_$AR(e = this._$AA.nextSibling, t) {
			for (this._$AP?.(!1, !0, t); e !== this._$AB;) {
				let t = fe(e).nextSibling;
				fe(e).remove(), e = t;
			}
		}
		setConnected(e) {
			this._$AM === void 0 && (this._$Cv = e, this._$AP?.(e));
		}
	}, U = class {
		get tagName() {
			return this.element.tagName;
		}
		get _$AU() {
			return this._$AM._$AU;
		}
		constructor(e, t, n, r, i) {
			this.type = 1, this._$AH = z, this._$AN = void 0, this.element = e, this.name = t, this._$AM = r, this.options = i, n.length > 2 || n[0] !== "" || n[1] !== "" ? (this._$AH = Array(n.length - 1).fill(/* @__PURE__ */ new String()), this.strings = n) : this._$AH = z;
		}
		_$AI(e, t = this, n, r) {
			let i = this.strings, a = !1;
			if (i === void 0) e = v(this, e, t, 0), a = !D(e) || e !== this._$AH && e !== R, a && (this._$AH = e);
			else {
				let r = e, o, s;
				for (e = i[0], o = 0; o < i.length - 1; o++) s = v(this, r[n + o], t, o), s === R && (s = this._$AH[o]), a ||= !D(s) || s !== this._$AH[o], s === z ? e = z : e !== z && (e += (s ?? "") + i[o + 1]), this._$AH[o] = s;
			}
			a && !r && this.j(e);
		}
		j(e) {
			e === z ? this.element.removeAttribute(this.name) : this.element.setAttribute(this.name, e ?? "");
		}
	}, ye = class extends U {
		constructor() {
			super(...arguments), this.type = 3;
		}
		j(e) {
			this.element[this.name] = e === z ? void 0 : e;
		}
	}, be = class extends U {
		constructor() {
			super(...arguments), this.type = 4;
		}
		j(e) {
			this.element.toggleAttribute(this.name, !!e && e !== z);
		}
	}, xe = class extends U {
		constructor(e, t, n, r, i) {
			super(e, t, n, r, i), this.type = 5;
		}
		_$AI(e, t = this) {
			if ((e = v(this, e, t, 0) ?? z) === R) return;
			let n = this._$AH, r = e === z && n !== z || e.capture !== n.capture || e.once !== n.once || e.passive !== n.passive, i = e !== z && (n === z || r);
			r && this.element.removeEventListener(this.name, this, n), i && this.element.addEventListener(this.name, this, e), this._$AH = e;
		}
		handleEvent(e) {
			typeof this._$AH == "function" ? this._$AH.call(this.options?.host ?? this.element, e) : this._$AH.handleEvent(e);
		}
	}, Se = class {
		constructor(e, t, n) {
			this.element = e, this.type = 6, this._$AN = void 0, this._$AM = t, this.options = n;
		}
		get _$AU() {
			return this._$AM._$AU;
		}
		_$AI(e) {
			v(this, e);
		}
	}, (0, y.litHtmlPolyfillSupport)?.(V, H), (y.litHtmlVersions ??= []).push("3.3.3"), Ce = (e, t, n) => {
		let r = n?.renderBefore ?? t, i = r._$litPart$;
		if (i === void 0) {
			let e = n?.renderBefore ?? null;
			r._$litPart$ = i = new H(t.insertBefore(E(), e), e, void 0, n ?? {});
		}
		return i._$AI(e), i;
	};
})), G, K, we = t((() => {
	_(), _(), W(), W(), G = globalThis, K = class extends g {
		constructor() {
			super(...arguments), this.renderOptions = { host: this }, this._$Do = void 0;
		}
		createRenderRoot() {
			let e = super.createRenderRoot();
			return this.renderOptions.renderBefore ??= e.firstChild, e;
		}
		update(e) {
			let t = this.render();
			this.hasUpdated || (this.renderOptions.isConnected = this.isConnected), super.update(e), this._$Do = Ce(t, this.renderRoot, this.renderOptions);
		}
		connectedCallback() {
			super.connectedCallback(), this._$Do?.setConnected(!0);
		}
		disconnectedCallback() {
			super.disconnectedCallback(), this._$Do?.setConnected(!1);
		}
		render() {
			return R;
		}
	}, K._$litElement$ = !0, K.finalized = !0, G.litElementHydrateSupport?.({ LitElement: K }), (0, G.litElementPolyfillSupport)?.({ LitElement: K }), (G.litElementVersions ??= []).push("4.2.2");
})), Te = t((() => {})), Ee = t((() => {
	_(), W(), we(), Te();
})), q, De = t((() => {
	q = (e) => (t, n) => {
		n === void 0 ? customElements.define(e, t) : n.addInitializer(() => {
			customElements.define(e, t);
		});
	};
}));
// node_modules/@lit/reactive-element/decorators/property.js
function J(e) {
	return (t, n) => typeof n == "object" ? ke(e, t, n) : ((e, t, n) => {
		let r = t.hasOwnProperty(n);
		return t.constructor.createProperty(n, e), r ? Object.getOwnPropertyDescriptor(t, n) : void 0;
	})(e, t, n);
}
var Oe, ke, Ae = t((() => {
	_(), Oe = {
		attribute: !0,
		type: String,
		converter: m,
		reflect: !1,
		hasChanged: h
	}, ke = (e = Oe, t, n) => {
		let { kind: r, metadata: i } = n, a = globalThis.litPropertyMetadata.get(i);
		if (a === void 0 && globalThis.litPropertyMetadata.set(i, a = /* @__PURE__ */ new Map()), r === "setter" && ((e = Object.create(e)).wrapped = !0), a.set(n.name, e), r === "accessor") {
			let { name: r } = n;
			return {
				set(n) {
					let i = t.get.call(this);
					t.set.call(this, n), this.requestUpdate(r, i, e, !0, n);
				},
				init(t) {
					return t !== void 0 && this.C(r, void 0, e, t), t;
				}
			};
		}
		if (r === "setter") {
			let { name: r } = n;
			return function(n) {
				let i = this[r];
				t.call(this, n), this.requestUpdate(r, i, e, !0, n);
			};
		}
		throw Error("Unsupported decorator location: " + r);
	};
}));
// node_modules/@lit/reactive-element/decorators/state.js
function je(e) {
	return J({
		...e,
		state: !0,
		attribute: !1
	});
}
var Me = t((() => {
	Ae();
})), Ne = t((() => {})), Pe = t((() => {})), Fe = t((() => {})), Ie = t((() => {})), Le = t((() => {})), Re = t((() => {
	De(), Ae(), Me(), Ne(), Pe(), Fe(), Ie(), Le();
}));
Ee(), Re();
var ze = {
	ATTRIBUTE: 1,
	CHILD: 2,
	PROPERTY: 3,
	BOOLEAN_ATTRIBUTE: 4,
	EVENT: 5,
	ELEMENT: 6
}, Be = (e) => (...t) => ({
	_$litDirective$: e,
	values: t
}), Ve = class {
	constructor(e) {}
	get _$AU() {
		return this._$AM._$AU;
	}
	_$AT(e, t, n) {
		this._$Ct = e, this._$AM = t, this._$Ci = n;
	}
	_$AS(e, t) {
		return this.update(e, t);
	}
	update(e, t) {
		return this.render(...t);
	}
};
// node_modules/lit-html/directives/class-map.js
W();
var He = Be(class extends Ve {
	constructor(e) {
		if (super(e), e.type !== ze.ATTRIBUTE || e.name !== "class" || e.strings?.length > 2) throw Error("`classMap()` can only be used in the `class` attribute and must be the only part in the attribute.");
	}
	render(e) {
		return " " + Object.keys(e).filter((t) => e[t]).join(" ") + " ";
	}
	update(e, [t]) {
		if (this.st === void 0) {
			this.st = /* @__PURE__ */ new Set(), e.strings !== void 0 && (this.nt = new Set(e.strings.join(" ").split(/\s/).filter((e) => e !== "")));
			for (let e in t) t[e] && !this.nt?.has(e) && this.st.add(e);
			return this.render(t);
		}
		let n = e.element.classList;
		for (let e of this.st) e in t || (n.remove(e), this.st.delete(e));
		for (let e in t) {
			let r = !!t[e];
			r === this.st.has(e) || this.nt?.has(e) || (r ? (n.add(e), this.st.add(e)) : (n.remove(e), this.st.delete(e)));
		}
		return R;
	}
}), Ue = /* @__PURE__ */ new Set([
	"unknown",
	"unavailable",
	"none",
	""
]), We = 10;
function Ge(e) {
	return e === void 0 || Ue.has(e);
}
function Ke(e) {
	let t = /_(\d+)$/.exec(e);
	return t ? Number(t[1]) : 0;
}
function qe(e, t) {
	let n = Je(e, t), r = Ye(e, t);
	return n && n.departures.length >= r.departures.length ? n : {
		departures: r.departures,
		favorite: r.favorite ?? n?.favorite ?? null,
		progress: r.progress ?? n?.progress ?? null
	};
}
function Je(e, t) {
	let n = e.entities?.[t]?.device_id;
	if (!n) return null;
	let r = Object.values(e.entities).filter((e) => e.device_id === n), i = (e) => r.filter((t) => t.translation_key === e).map((e) => e.entity_id), a = i("departure").sort((e, t) => Ke(e) - Ke(t)), o = [...i("next_departure"), ...a];
	return o.length ? {
		departures: o,
		favorite: i("next_favorite")[0] ?? null,
		progress: i("stops_away")[0] ?? null
	} : null;
}
function Ye(e, t) {
	let n = t.replace(/_next_departure$/, ""), r = (t) => e.states[t] ? t : null, i = [t];
	for (let e = 2; e <= We; e++) {
		let t = r(`${n}_departure_${e}`);
		t && i.push(t);
	}
	return {
		departures: i,
		favorite: r(`${n}_next_favorite`),
		progress: r(`${n}_stops_away`)
	};
}
function Y(e) {
	return typeof e == "string" && e !== "" ? e : null;
}
function Xe(e, t) {
	let n = e.states[t];
	if (!n || Ge(n.state)) return null;
	let r = new Date(n.state);
	if (Number.isNaN(r.getTime())) return null;
	let i = n.attributes ?? {}, a = i.delay_minutes, o = Array.isArray(i.cars) ? i.cars : [], s = Array.isArray(i.alerts) ? i.alerts.filter((e) => typeof e == "string") : [];
	return {
		entityId: t,
		scheduled: r,
		trainId: Y(i.train_id),
		favorite: i.favorite === !0,
		track: Y(i.track),
		signaledTrack: Y(i.signaled_track),
		status: Y(i.status),
		statusText: Y(i.status_text),
		delayMinutes: typeof a == "number" ? a : null,
		crowding: Y(i.crowding),
		cars: o,
		alerts: s
	};
}
function Ze(e, t, n) {
	if (!e.states[t]) return "missing";
	let r = n.departures.map((t) => e.states[t]?.state).filter((e) => e !== void 0);
	return r.length > 0 && r.every((e) => e === "unavailable") ? "unavailable" : "ok";
}
function Qe(e, t) {
	return t.departures.map((t) => Xe(e, t)).filter((e) => e !== null);
}
function $e(e) {
	return e.some((e) => e.track !== null);
}
function et(e, t) {
	if (e) return {
		departure: e,
		tracking: !0,
		allCancelled: !1
	};
	let n = t.find((e) => e.status !== "cancelled");
	return {
		departure: n ?? null,
		tracking: !1,
		allCancelled: !n && t.length > 0
	};
}
// src/format.ts
function X(e) {
	return e.delayMinutes !== null && e.delayMinutes > 0 && e.status !== "departed" ? new Date(e.scheduled.getTime() + e.delayMinutes * 6e4) : e.scheduled;
}
function tt(e, t) {
	return Math.round((e.getTime() - t.getTime()) / 6e4);
}
var nt = new Intl.DateTimeFormat("en-US", {
	hour: "numeric",
	minute: "2-digit",
	hour12: !0
});
function rt(e) {
	return nt.format(e);
}
function it(e) {
	return nt.format(e).replace(/\s?[AP]M$/i, "");
}
function at(e) {
	return e < 0 ? {
		value: "Departed",
		unit: !1
	} : e === 0 ? {
		value: "Now",
		unit: !1
	} : {
		value: String(e),
		unit: !0
	};
}
var ot = 10, st = 25;
function ct(e, t, n) {
	return e.track ? {
		text: `Track ${e.track}`,
		tone: "accent"
	} : e.status === "cancelled" ? null : e.signaledTrack ? {
		text: `Track ${e.signaledTrack} (likely)`,
		tone: "accent"
	} : n ? t <= 6 ? {
		text: "⚠️ Track overdue",
		tone: "bad"
	} : t <= ot ? {
		text: "Track due any minute",
		tone: "muted"
	} : t <= st ? {
		text: `Track due in ~${t - 9} min`,
		tone: "muted"
	} : {
		text: "Track not posted yet",
		tone: "muted"
	} : {
		text: "Track not posted",
		tone: "muted"
	};
}
function lt(e, t, n) {
	return e.track ? {
		text: e.track,
		tone: "accent",
		label: `Track ${e.track}`
	} : e.status === "cancelled" ? {
		text: "—",
		tone: "muted",
		label: "Track not posted"
	} : e.signaledTrack ? {
		text: `${e.signaledTrack}?`,
		tone: "accent",
		label: `Track ${e.signaledTrack} (likely)`
	} : n && t <= 6 ? {
		text: "⚠️",
		tone: "bad",
		label: "Track overdue"
	} : {
		text: "—",
		tone: "muted",
		label: "Track not posted"
	};
}
function ut(e) {
	return e.statusText ? e.status === "cancelled" ? {
		text: e.statusText,
		tone: "bad"
	} : e.delayMinutes ? {
		text: e.statusText,
		tone: "warn"
	} : {
		text: e.statusText,
		tone: "muted"
	} : null;
}
function dt(e) {
	return e.crowding === "heavy" ? {
		text: "Busy",
		tone: "warn"
	} : e.crowding === "moderate" ? {
		text: "Filling up",
		tone: "muted"
	} : null;
}
var ft = {
	muted: 0,
	accent: 1,
	warn: 2,
	bad: 3
};
function pt(e) {
	let t = "accent";
	for (let n of e) n && ft[n.tone] > ft[t] && (t = n.tone);
	return t;
}
var mt = {
	light: 0,
	moderate: 1,
	heavy: 2
};
function ht(e) {
	let t = null, n = 1e400, r = -1e400;
	for (let i of e) {
		let e = i.crowding ? mt[i.crowding] : void 0;
		e !== void 0 && i.position && (e < n && (n = e, t = i.position), r = Math.max(r, e));
	}
	return t !== null && r > n ? t : null;
}
// \0@oxc-project+runtime@0.162.0/helpers/esm/decorate.js
function Z(e, t, n, r) {
	var i = arguments.length, a = i < 3 ? t : r === null ? r = Object.getOwnPropertyDescriptor(t, n) : r, o;
	if (typeof Reflect == "object" && typeof Reflect.decorate == "function") a = Reflect.decorate(e, t, n, r);
	else for (var s = e.length - 1; s >= 0; s--) (o = e[s]) && (a = (i < 3 ? o(a) : i > 3 ? o(t, n, a) : o(t, n)) || a);
	return i > 3 && a && Object.defineProperty(t, n, a), a;
}
var gt = /* @__PURE__ */ n({ NJTransitDeparturesEditor: () => Q }), _t, vt, Q, yt = t((() => {
	_t = [{
		name: "entity",
		required: !0,
		selector: { entity: {
			integration: "njtransit",
			domain: "sensor",
			device_class: "timestamp"
		} }
	}, {
		name: "title",
		selector: { text: {} }
	}], vt = {
		entity: "Commute (any departure sensor)",
		title: "Heading (optional)"
	}, Q = class extends K {
		setConfig(e) {
			this._config = e;
		}
		render() {
			return !this.hass || !this._config ? z : L`
      <ha-form
        .hass=${this.hass}
        .data=${this._config}
        .schema=${_t}
        .computeLabel=${(e) => vt[e.name] ?? e.name}
        @value-changed=${this._changed}
      ></ha-form>
    `;
		}
		_changed(e) {
			this.dispatchEvent(new CustomEvent("config-changed", {
				detail: { config: e.detail.value },
				bubbles: !0,
				composed: !0
			}));
		}
	}, Z([J({ attribute: !1 })], Q.prototype, "hass", void 0), Z([je()], Q.prototype, "_config", void 0), Q = Z([q("njtransit-departures-editor")], Q);
}));
Ee(), Re();
var bt = 1e4, $ = class extends K {
	constructor(...e) {
		super(...e), this._now = /* @__PURE__ */ new Date();
	}
	setConfig(e) {
		if (!e) throw Error("Invalid configuration");
		this._config = e;
	}
	getCardSize() {
		return 8;
	}
	static async getConfigElement() {
		return await Promise.resolve().then(() => (yt(), gt)), document.createElement("njtransit-departures-editor");
	}
	static getStubConfig(e) {
		return {
			type: "custom:njtransit-departures",
			entity: Object.keys(e.states).find((e) => e.endsWith("_next_departure")) ?? ""
		};
	}
	connectedCallback() {
		super.connectedCallback(), this._timer && clearInterval(this._timer), this._now = /* @__PURE__ */ new Date(), this._timer = setInterval(() => {
			this._now = /* @__PURE__ */ new Date();
		}, bt);
	}
	disconnectedCallback() {
		super.disconnectedCallback(), this._timer &&= (clearInterval(this._timer), void 0);
	}
	render() {
		if (!this.hass || !this._config) return z;
		let e = this._config.title ? L`<h1 class="card-header">${this._config.title}</h1>` : z;
		if (!this._config.entity) return L`
        <ha-card class="muted">
          ${e}
          ${this._renderMessage("Select a commute", "Choose a departure sensor in the card configuration.")}
        </ha-card>
      `;
		let t = qe(this.hass, this._config.entity), n = Ze(this.hass, this._config.entity, t);
		if (n === "missing") return L`
        <ha-card class="warn">
          ${e}
          ${this._renderMessage("Entity not found", "Check the card configuration and select a commute departure sensor.")}
        </ha-card>
      `;
		if (n === "unavailable") return L`
        <ha-card class="warn">
          ${e}
          ${this._renderMessage("Departure board unavailable", "Unable to reach NJ Transit. Check the integration or your connection.")}
        </ha-card>
      `;
		let r = Qe(this.hass, t), { departure: i, tracking: a, allCancelled: o } = et(t.favorite ? Xe(this.hass, t.favorite) : null, r), s = $e(r), c = i ? this._pillsFor(i, s) : [], l = i ? pt(c) : o ? "bad" : "muted";
		return L`
      <ha-card class=${He({ [l]: !0 })}>
        ${e}
        ${i ? this._renderHero(i, c, {
			tracking: a,
			posting: s,
			progress: t.progress,
			favoriteEntity: t.favorite
		}) : this._renderEmpty(o)}
        ${r.length ? this._renderBoard(r, s) : z}
      </ha-card>
    `;
	}
	_pillsFor(e, t) {
		return [
			ct(e, tt(X(e), this._now), t),
			ut(e),
			dt(e)
		].filter((e) => e !== null);
	}
	_renderMessage(e, t) {
		return L`
      <div class="hero empty">
        <h2>${e}</h2>
        <p>${t}</p>
      </div>
    `;
	}
	_renderEmpty(e) {
		return this._renderMessage("Nothing on the board", e ? "Every upcoming departure is cancelled." : "No departures in the next couple of hours.");
	}
	_renderHero(e, t, n) {
		let { tracking: r, progress: i, favoriteEntity: a } = n, o = tt(X(e), this._now), { value: s, unit: c } = e.status === "cancelled" ? {
			value: "Cancelled",
			unit: !1
		} : at(o), l = ht(e.cars);
		return L`
      <div class="hero">
        <div
          class="hero-main"
          role="button"
          tabindex="0"
          aria-label=${this._departureLabel(e)}
          @click=${() => this._moreInfo(e.entityId)}
          @keydown=${(t) => this._activate(t, e.entityId)}
        >
          <div class="countdown">
            ${s}${c ? L`<span class="unit">min</span>` : z}
          </div>
          <h2>
            <span class="clock">${rt(e.scheduled)}</span>
            ${e.trainId ? L`<span class="train">Train ${e.trainId}</span>` : z}
          </h2>
          <div class="pills">${t.map((e) => this._renderPill(e))}</div>
          ${l ? L`<p class="hint">${xt(l)} cars are emptier</p>` : z}
          ${r ? this._renderProgress(i) : z}
        </div>
        ${e.alerts.map((e) => L`<div class="alert" role="note">${e}</div>`)}
        ${r ? z : this._renderWaiting(a)}
      </div>
    `;
	}
	_renderProgress(e) {
		let t = e ? this.hass.states[e] : void 0;
		if (!t || !/^\d+$/.test(t.state)) return z;
		let n = Number(t.state), r = t.attributes.next_stop;
		return L`
      <hr />
      <p class="progress">
        ${n === 0 ? "Arriving now" : L`<strong>${n}</strong> ${n === 1 ? "stop" : "stops"} away`}
        ${typeof r == "string" && r ? L` · next ${r}` : z}
      </p>
    `;
	}
	_renderWaiting(e) {
		let t = e ? this.hass.states[e]?.attributes.favorites : void 0;
		return !Array.isArray(t) || t.length === 0 ? z : L`
      <p class="hint">
        Waiting for ${t.join(", ")} — not on the board yet.
      </p>
    `;
	}
	_renderBoard(e, t) {
		return L`
      <div class="board">
        <table>
          <thead>
            <tr>
              <th scope="col">Departs</th>
              <th scope="col">Train</th>
              <th scope="col"><abbr title="Track">Trk</abbr></th>
              <th scope="col"><span class="sr-only">Status</span></th>
            </tr>
          </thead>
          <tbody>
            ${e.map((e) => this._renderRow(e, t))}
          </tbody>
        </table>
      </div>
    `;
	}
	_renderRow(e, t) {
		let n = tt(X(e), this._now), r = ut(e), i = n > 0 ? `${n}m` : n === 0 ? "now" : "dep";
		return L`
      <tr
        tabindex="0"
        aria-label=${this._departureLabel(e)}
        @click=${() => this._moreInfo(e.entityId)}
        @keydown=${(t) => this._activate(t, e.entityId)}
      >
        <td>
          <strong>${it(e.scheduled)}</strong>
          <span class="relative">${i}</span>
        </td>
        <td>
          ${e.trainId}${e.favorite ? L`<span aria-hidden="true"> ⭐</span
                ><span class="sr-only"> (favourite)</span>` : z}
        </td>
        <td>${this._renderPill(lt(e, n, t))}</td>
        <td>${r ? this._renderPill(r) : z}</td>
      </tr>
    `;
	}
	_renderPill(e) {
		return L`<span
      class=${He({
			pill: !0,
			[e.tone]: !0
		})}
      aria-label=${e.label ?? z}
      title=${e.label ?? z}
      >${e.text}</span
    >`;
	}
	_departureLabel(e) {
		let t = [];
		return e.trainId && t.push(`Train ${e.trainId}`), t.push(rt(e.scheduled)), e.favorite && t.push("favourite"), e.track ? t.push(`Track ${e.track}`) : e.signaledTrack && e.status !== "cancelled" && t.push(`Track ${e.signaledTrack} (likely)`), e.statusText ? t.push(e.statusText) : e.status === "cancelled" && t.push("Cancelled"), t.join(", ");
	}
	_activate(e, t) {
		(e.key === "Enter" || e.key === " ") && (e.preventDefault(), this._moreInfo(t));
	}
	_moreInfo(e) {
		this.dispatchEvent(new CustomEvent("hass-more-info", {
			detail: { entityId: e },
			bubbles: !0,
			composed: !0
		}));
	}
	static {
		this.styles = l`
    :host {
      /* The board sends #00953b as the color of the Morristown Line. Other
         lines send their own color, but the feed also uses that field to show
         cancellations. So it is not a reliable line color, and the integration
         does not show it. Change this value to the color of your line. */
      --njtransit-accent: #00953b;

      /* Each card sets this from the worst thing on it. The background tint,
         the top line and the row highlight use it. See cardMood in pills.ts. */
      --mood: var(--njtransit-accent);

      --njt-radius: 18px;
      --njt-gutter: 18px;
      /* Secondary text, mixed toward primary text, so that text on the 13%
         corner tint has a contrast of WCAG AA (4.5:1) in all moods, in light and
         dark HA themes (the lowest is 4.56:1 in dark warn, 8.26:1+ in light). */
      --njt-secondary: color-mix(
        in oklab,
        var(--secondary-text-color) 50%,
        var(--primary-text-color)
      );
      display: block;
      container-type: inline-size;
    }

    /* All tinted surfaces here use these three expressions. They mix in oklab,
       so the result keeps its lightness for all colors. They mix the color with
       the *theme's* text color, so one stylesheet works for both themes. With a
       light theme, the color becomes darker. With a dark theme, it becomes
       lighter. So a dark green that you cannot read on almost black needs no
       special case.

       --ink is how much of the color goes into the text. We measured it, and did
       not choose it. At 70% for all colors, the amber pill had a contrast of
       3.33:1 against its own tint in a light theme. That fails WCAG AA for text
       of this size. Green and red had 4.2 in a dark theme. Amber needs much more
       of the text color than the others, because the only way to make a light
       color darker is to mix in more of the text color. */
    .pill,
    .alert {
      --ink: 58%;
      background: color-mix(in oklab, var(--tone) 14%, transparent);
      color: color-mix(
        in oklab,
        var(--tone) var(--ink),
        var(--primary-text-color)
      );
      box-shadow: inset 0 0 0 1px
        color-mix(in oklab, var(--tone) 28%, transparent);
    }

    ha-card {
      position: relative;
      border: none;
      border-radius: var(--njt-radius);
      overflow: hidden;
      background: var(--card-background-color);
      /* The focus outline is mixed with primary text, so that it has a contrast
         of WCAG 1.4.11 (3:1) in all moods, also light-theme warn (4.66:1 on tint). */
      --njt-focus: color-mix(
        in oklab,
        var(--mood) 55%,
        var(--primary-text-color)
      );
    }

    ha-card.warn {
      --mood: var(--warning-color);
    }

    ha-card.bad {
      --mood: var(--error-color);
    }

    ha-card.muted {
      --mood: var(--secondary-text-color);
    }

    /* The tint, as a color in the corner, not a border. A 3px line across
       the top looks like an old status bar. This looks as if a light shines on
       the card. */
    ha-card::before {
      content: "";
      position: absolute;
      inset: 0;
      pointer-events: none;
      background: radial-gradient(
        95% 65% at 0% 0%,
        color-mix(in oklab, var(--mood) 13%, transparent),
        transparent 68%
      );
      transition: background 600ms ease;
    }

    /* The rest of the top border: a thin line that fades out and does not
       stop suddenly, so it looks like an edge with the same light on it. */
    ha-card::after {
      content: "";
      position: absolute;
      inset: 0 0 auto;
      height: 2px;
      pointer-events: none;
      background: linear-gradient(
        90deg,
        var(--mood),
        color-mix(in oklab, var(--mood) 20%, transparent) 55%,
        transparent
      );
    }

    .card-header {
      position: relative;
      margin: 0;
      padding: 16px var(--njt-gutter) 0;
      font-size: 1.05rem;
      font-weight: 600;
      letter-spacing: -0.01em;
    }

    .hero {
      position: relative;
      padding: 18px var(--njt-gutter) 20px;
    }

    .hero-main {
      cursor: pointer;
      -webkit-tap-highlight-color: transparent;
      border-radius: 10px;
    }

    .hero-main:focus-visible {
      outline: 2px solid var(--njt-focus);
      outline-offset: 4px;
    }

    .countdown {
      display: flex;
      align-items: baseline;
      gap: 0.12em;
      font-size: clamp(3rem, 17cqi, 4rem);
      font-weight: 750;
      line-height: 0.92;
      letter-spacing: -0.045em;
      font-variant-numeric: tabular-nums;
      /* Not the mood color. You still read the number of a late train, and
         amber makes the main thing on this card more difficult to read. */
      color: var(--primary-text-color);
      margin-bottom: 6px;
    }

    /* The unit is small, so the number is the main thing on the card. */
    .unit {
      font-size: 0.26em;
      font-weight: 650;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: var(--njt-secondary);
      transform: translateY(-0.55em);
    }

    h2 {
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      gap: 0 8px;
      margin: 0 0 14px;
      font-size: 0.9rem;
      font-weight: 500;
      font-variant-numeric: tabular-nums;
    }

    .hero.empty h2 {
      display: block;
      margin: 0 0 6px;
      font-size: 1.15rem;
      font-weight: 650;
      letter-spacing: -0.01em;
    }

    .clock {
      color: var(--primary-text-color);
      font-weight: 650;
    }

    .train {
      color: var(--njt-secondary);
    }

    /* The separator between the two. It is drawn, not typed, so it never
       goes on a separate line when the card is narrow. */
    .train::before {
      content: "";
      display: inline-block;
      width: 3px;
      height: 3px;
      margin-right: 8px;
      border-radius: 50%;
      background: currentColor;
      vertical-align: 0.22em;
      opacity: 0.55;
    }

    p {
      margin: 0;
      line-height: 1.55;
    }

    .hint {
      margin-top: 12px;
      color: var(--njt-secondary);
      font-size: 0.9rem;
    }

    hr {
      border: none;
      border-top: 1px solid
        color-mix(in oklab, var(--divider-color) 60%, transparent);
      margin: 16px 0 12px;
    }

    .progress {
      font-size: 0.95rem;
    }

    .pills {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
    }

    .pill {
      --tone: var(--njtransit-accent);
      font-size: 0.78rem;
      font-weight: 650;
      letter-spacing: 0.005em;
      white-space: nowrap;
      padding: 4px 11px;
      border-radius: 999px;
    }

    .pill.bad {
      --tone: var(--error-color);
    }

    .pill.warn {
      --tone: var(--warning-color);
      --ink: 34%;
    }

    .pill.muted {
      --tone: var(--secondary-text-color);
      font-weight: 600;
    }

    .alert {
      --tone: var(--error-color);
      margin: 14px 0 0;
      padding: 10px 13px;
      border-radius: 10px;
      font-size: 0.9rem;
      line-height: 1.5;
    }

    .board {
      position: relative;
      padding: 0 var(--njt-gutter) 8px;
      overflow-x: auto;
    }

    table {
      width: 100%;
      border-collapse: collapse;
      font-variant-numeric: tabular-nums;
    }

    th {
      padding: 0 6px 8px 0;
      border-bottom: 1px solid
        color-mix(in oklab, var(--divider-color) 70%, transparent);
      text-align: left;
      font-size: 0.63rem;
      font-weight: 700;
      letter-spacing: 0.14em;
      text-transform: uppercase;
      color: var(--secondary-text-color);
    }

    abbr {
      text-decoration: none;
    }

    .sr-only {
      position: absolute;
      width: 1px;
      height: 1px;
      padding: 0;
      margin: -1px;
      overflow: hidden;
      clip: rect(0, 0, 0, 0);
      white-space: nowrap;
      border: 0;
    }

    td {
      padding: 11px 6px 11px 0;
      border-bottom: 1px solid
        color-mix(in oklab, var(--divider-color) 35%, transparent);
      font-size: 0.96rem;
      white-space: nowrap;
    }

    /* You tap the row, so the highlight must go to the edge of the card,
       not stop at the padding of the table. */
    tbody tr {
      cursor: pointer;
      -webkit-tap-highlight-color: transparent;
      box-shadow: 0 0 0 0 transparent;
      transition:
        background-color 120ms ease,
        box-shadow 120ms ease;
    }

    tbody tr:hover,
    tbody tr:active {
      background: color-mix(in oklab, var(--mood) 8%, transparent);
      box-shadow:
        calc(var(--njt-gutter) * -1) 0 0 0
          color-mix(in oklab, var(--mood) 8%, transparent),
        var(--njt-gutter) 0 0 0 color-mix(in oklab, var(--mood) 8%, transparent);
    }

    tbody tr:focus-visible {
      outline: 2px solid var(--njt-focus);
      outline-offset: -2px;
    }

    tbody tr:last-child td {
      border-bottom: none;
    }

    .relative {
      font-size: 0.8rem;
      color: var(--secondary-text-color);
      margin-left: 5px;
    }

    .board .pill {
      font-size: 0.74rem;
      padding: 3px 9px;
    }

    /* You must see a red pill without reading. The animation is slow and
       small, because it is next to a number that someone wants to read. */
    @media (prefers-reduced-motion: no-preference) {
      .pills .pill.bad {
        animation: attention 2.6s ease-in-out infinite;
      }
    }

    @keyframes attention {
      0%,
      100% {
        box-shadow: inset 0 0 0 1px
          color-mix(in oklab, var(--tone) 28%, transparent);
      }
      50% {
        box-shadow: inset 0 0 0 1px
          color-mix(in oklab, var(--tone) 70%, transparent);
      }
    }

    /* Narrow columns, and the phone that this card is for. */
    @container (max-width: 330px) {
      :host {
        --njt-gutter: 14px;
      }

      th {
        padding-right: 4px;
      }

      td {
        font-size: 0.9rem;
        padding: 9px 4px 9px 0;
      }

      .board .pill {
        font-size: 0.72rem;
        padding: 2px 7px;
      }

      .relative {
        display: none;
      }
    }
  `;
	}
};
Z([J({ attribute: !1 })], $.prototype, "hass", void 0), Z([je()], $.prototype, "_config", void 0), Z([je()], $.prototype, "_now", void 0), $ = Z([q("njtransit-departures")], $);
function xt(e) {
	return e.charAt(0).toUpperCase() + e.slice(1);
}
window.customCards = window.customCards ?? [], window.customCards.push({
	type: "njtransit-departures",
	name: "NJ Transit departures",
	description: "The next train out, why it might not be the one you want, and the board behind it.",
	preview: !0,
	documentationURL: "https://github.com/dknowles2/ha-njtransit"
}), console.info("%c NJ TRANSIT %c card loaded ", "font-weight:700", "");
