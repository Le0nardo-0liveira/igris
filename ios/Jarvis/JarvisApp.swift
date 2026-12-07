import SwiftUI
import WebKit

@main
struct JarvisApp: App {
    var body: some Scene {
        WindowGroup { RootView() }
    }
}

/// Primeira vez: pede o link do painel (com ?t=token). Depois abre direto.
/// O cookie do token fica guardado pelo WebKit, então o link limpo continua funcionando.
struct RootView: View {
    @AppStorage("painelURL") private var painelURL = ""
    @State private var editando = false

    var body: some View {
        ZStack {
            Color(red: 0.02, green: 0.03, blue: 0.05).ignoresSafeArea()
            if painelURL.isEmpty || editando {
                SetupView(url: $painelURL, editando: $editando)
            } else {
                PainelView(url: painelURL, onErro: { editando = true })
                    .ignoresSafeArea(edges: .bottom)
            }
        }
        .preferredColorScheme(.dark)
    }
}

struct SetupView: View {
    @Binding var url: String
    @Binding var editando: Bool
    @State private var texto = ""

    var body: some View {
        VStack(spacing: 18) {
            Text("Jarvis").font(.largeTitle.bold())
            Text("Cole o link do painel que aparece no Mac (ex.: http://192.168.1.221:8765/?t=…). O iPhone precisa estar no mesmo Wi-Fi.")
                .font(.callout).foregroundStyle(.secondary).multilineTextAlignment(.center)
            TextField("http://…", text: $texto)
                .textInputAutocapitalization(.never).autocorrectionDisabled()
                .keyboardType(.URL).padding(12)
                .background(.white.opacity(0.08), in: RoundedRectangle(cornerRadius: 12))
            Button("Conectar") {
                var t = texto.trimmingCharacters(in: .whitespacesAndNewlines)
                if !t.hasPrefix("http") { t = "http://" + t }
                url = t
                editando = false
            }
            .buttonStyle(.borderedProminent)
            .disabled(texto.trimmingCharacters(in: .whitespaces).isEmpty)
        }
        .padding(24)
        .onAppear { texto = url }
    }
}

struct PainelView: UIViewRepresentable {
    let url: String
    let onErro: () -> Void

    func makeCoordinator() -> Coordinator { Coordinator(onErro: onErro) }

    func makeUIView(context: Context) -> WKWebView {
        let cfg = WKWebViewConfiguration()
        cfg.websiteDataStore = .default()          // guarda o cookie do token
        cfg.allowsInlineMediaPlayback = true
        cfg.mediaTypesRequiringUserActionForPlayback = []
        let web = WKWebView(frame: .zero, configuration: cfg)
        web.isOpaque = false
        web.backgroundColor = .clear
        web.scrollView.backgroundColor = .clear
        web.scrollView.contentInsetAdjustmentBehavior = .never
        web.navigationDelegate = context.coordinator
        web.uiDelegate = context.coordinator
        web.allowsBackForwardNavigationGestures = true

        // puxar para baixo recarrega
        let refresh = UIRefreshControl()
        refresh.addTarget(context.coordinator, action: #selector(Coordinator.recarregar(_:)), for: .valueChanged)
        web.scrollView.refreshControl = refresh
        context.coordinator.web = web

        // segurar 3 dedos = trocar o link
        let lp = UILongPressGestureRecognizer(target: context.coordinator, action: #selector(Coordinator.trocarLink(_:)))
        lp.numberOfTouchesRequired = 3
        web.addGestureRecognizer(lp)

        if let u = URL(string: url) { web.load(URLRequest(url: u)) }
        return web
    }

    func updateUIView(_ web: WKWebView, context: Context) {}

    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate {
        weak var web: WKWebView?
        let onErro: () -> Void
        init(onErro: @escaping () -> Void) { self.onErro = onErro }

        @objc func recarregar(_ sender: UIRefreshControl) {
            web?.reload()
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.8) { sender.endRefreshing() }
        }

        @objc func trocarLink(_ g: UILongPressGestureRecognizer) {
            if g.state == .began { onErro() }
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            mostrarErro(webView, error)
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            mostrarErro(webView, error)
        }

        private func mostrarErro(_ webView: WKWebView, _ error: Error) {
            if (error as NSError).code == NSURLErrorCancelled { return }
            let alerta = UIAlertController(
                title: "Sem conexão com o Jarvis",
                message: "Confira se o Jarvis está aberto no Mac e se o iPhone está no mesmo Wi-Fi.\n\n\(error.localizedDescription)",
                preferredStyle: .alert)
            alerta.addAction(UIAlertAction(title: "Tentar de novo", style: .default) { _ in webView.reload() })
            alerta.addAction(UIAlertAction(title: "Trocar link", style: .default) { _ in self.onErro() })
            webView.window?.rootViewController?.present(alerta, animated: true)
        }

        // microfone/câmera do painel sem perguntar de novo a cada vez (iOS 15+)
        @available(iOS 15.0, *)
        func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
                     initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                     decisionHandler: @escaping (WKPermissionDecision) -> Void) {
            decisionHandler(.grant)
        }

        // links para outros sites abrem no Safari
        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            if let u = action.request.url, action.navigationType == .linkActivated,
               u.host != webView.url?.host {
                UIApplication.shared.open(u)
                decisionHandler(.cancel); return
            }
            decisionHandler(.allow)
        }

        // window.alert / confirm do painel
        func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                     initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
            let a = UIAlertController(title: nil, message: message, preferredStyle: .alert)
            a.addAction(UIAlertAction(title: "OK", style: .default) { _ in completionHandler() })
            webView.window?.rootViewController?.present(a, animated: true)
        }

        func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                     initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
            let a = UIAlertController(title: nil, message: message, preferredStyle: .alert)
            a.addAction(UIAlertAction(title: "Cancelar", style: .cancel) { _ in completionHandler(false) })
            a.addAction(UIAlertAction(title: "OK", style: .default) { _ in completionHandler(true) })
            webView.window?.rootViewController?.present(a, animated: true)
        }
    }
}
