{{- define "partcad-server.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "partcad-server.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 52 | trimSuffix "-" }}
{{- else if contains (include "partcad-server.name" .) .Release.Name }}
{{- .Release.Name | trunc 52 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name (include "partcad-server.name" .) | trunc 52 | trimSuffix "-" }}
{{- end }}
{{- end }}

{{- define "partcad-server.selectorLabels" -}}
app.kubernetes.io/name: {{ include "partcad-server.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{- define "partcad-server.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" }}
{{ include "partcad-server.selectorLabels" . }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{- define "partcad-server.serviceAccountName" -}}
{{- if .Values.serviceAccount.create }}
{{- default (include "partcad-server.fullname" .) .Values.serviceAccount.name }}
{{- else }}
{{- default "default" .Values.serviceAccount.name }}
{{- end }}
{{- end }}

{{/*
The server's configuration: what this chart decides, and '.Values.config' over it.

A Host the server does not know is refused, so the service's own names are among those it
does. Whole, whatever a key of it is: nothing here has to know what the server can be told.
*/}}
{{- define "partcad-server.config" -}}
{{- $name := include "partcad-server.fullname" . }}
{{- $listener := dict "address" "0.0.0.0:8017" "auth" .Values.auth }}
{{- if .Values.tls.existingSecret }}
{{- $_ := set $listener "tls" (dict "certFile" "/etc/partcad/tls/tls.crt" "keyFile" "/etc/partcad/tls/tls.key") }}
{{- else }}
{{- $_ := set $listener "tlsTerminatedUpstream" true }}
{{- end }}
{{- with .Values.trustedProxies }}
{{- $_ := set $listener "trustedProxies" . }}
{{- end }}
{{- $own := list $name (printf "%s.%s" $name .Release.Namespace) (printf "%s.%s.svc" $name .Release.Namespace) (printf "%s.%s.svc.cluster.local" $name .Release.Namespace) "localhost" }}
{{- $config := dict
      "listen" (list $listener)
      "serverNames" (concat .Values.hostnames $own)
      "diagnostics" (dict "listen" nil)
      "shutdown" (dict "grace" .Values.shutdownGrace) }}
{{- if and .Values.existingSecret.name .Values.existingSecret.tokensKey }}
{{- $_ := set $config "auth" (dict "token" (dict "file" "/etc/partcad/secret/tokens")) }}
{{- end }}
{{- $whole := mergeOverwrite $config (deepCopy .Values.config) }}
{{- if not (or (and .Values.existingSecret.name .Values.existingSecret.tokensKey) .Values.firstToken.acceptInLog) }}
{{- range $whole.listen }}
{{- if has "token" .auth }}
{{- fail (include "partcad-server.noTokens" $) }}
{{- end }}
{{- end }}
{{- end }}
{{- if gt (int .Values.replicas) 1 }}
{{- $spaces := default (dict) $whole.workspaces }}
{{- if not $spaces.fixed }}
{{- fail "'replicas' is more than one, and the list of workspaces could be another on each: say 'config.workspaces.fixed: true'" }}
{{- end }}
{{- range $spaces.list }}
{{- if not .readOnly }}
{{- fail (printf "'replicas' is more than one, and what is written into the workspace '%s' would be on one of them alone: say 'readOnly: true' of it" .name) }}
{{- end }}
{{- end }}
{{- if .Values.firstToken.acceptInLog }}
{{- fail "'replicas' is more than one, and each would make a token the others do not know: give them one file of tokens ('existingSecret')" }}
{{- end }}
{{- if and .Values.persistence.enabled .Values.persistence.existingClaim }}
{{- fail "'replicas' is more than one, and 'persistence.existingClaim' is one volume: a server's state is its own" }}
{{- end }}
{{- end }}
{{- toYaml $whole }}
{{- end }}

{{/*
What a Service, an Ingress or a gateway is told, for a client to be kept on the pod that answered it last.

By a cookie where there is something that reads one, for a week. A Service of its own knows an
address and no more, and is told that.
*/}}
{{- define "partcad-server.ingressAnnotations" -}}
{{- $said := deepCopy .Values.ingress.annotations }}
{{- if gt (int .Values.replicas) 1 }}
{{- $class := .Values.ingress.className }}
{{- if eq $class "nginx" }}
{{- $said = merge $said (dict
      "nginx.ingress.kubernetes.io/affinity" "cookie"
      "nginx.ingress.kubernetes.io/affinity-mode" "persistent"
      "nginx.ingress.kubernetes.io/session-cookie-max-age" "604800"
      "nginx.ingress.kubernetes.io/session-cookie-expires" "604800") }}
{{- else if eq $class "alb" }}
{{- $key := "alb.ingress.kubernetes.io/target-group-attributes" }}
{{- $attributes := default "" (get $said $key) }}
{{- if not (contains "stickiness." $attributes) }}
{{- $sticky := "stickiness.enabled=true,stickiness.type=lb_cookie,stickiness.lb_cookie.duration_seconds=604800" }}
{{- $_ := set $said $key (join "," (compact (list $attributes $sticky))) }}
{{- end }}
{{- else if eq $class "azure-application-gateway" }}
{{- $said = merge $said (dict "appgw.ingress.kubernetes.io/cookie-based-affinity" "true") }}
{{- else if not (regexMatch "(?i)affinity|sticky|stickiness" (toJson $said)) }}
{{- fail (printf "'replicas' is more than one, and this chart does not know how the ingress class '%s' is told to keep a client on its pod: say it in 'ingress.annotations'" $class) }}
{{- end }}
{{- end }}
{{- if $said }}
{{- toYaml $said }}
{{- end }}
{{- end }}

{{- define "partcad-server.affinity" -}}
{{- $said := deepCopy .Values.affinity }}
{{- if and (gt (int .Values.replicas) 1) .Values.onePerNode }}
{{- $apart := dict
      "topologyKey" "kubernetes.io/hostname"
      "labelSelector" (dict "matchLabels" (include "partcad-server.selectorLabels" . | fromYaml)) }}
{{- $others := default (dict) $said.podAntiAffinity }}
{{- $required := append (default (list) $others.requiredDuringSchedulingIgnoredDuringExecution) $apart }}
{{- $_ := set $others "requiredDuringSchedulingIgnoredDuringExecution" $required }}
{{- $_ := set $said "podAntiAffinity" $others }}
{{- end }}
{{- if $said }}
{{- toYaml $said }}
{{- end }}
{{- end }}

{{/* What to do about a server that takes tokens and is given none. */}}
{{- define "partcad-server.noTokens" -}}
The server takes tokens and is given none, so it would say its first in the pod's log, which a cluster keeps. Make one, and give the server the file, which has its hash alone:

  pc server token add default --file tokens
  kubectl --namespace {{ .Release.Namespace }} create secret generic partcad --from-file=tokens

and set 'existingSecret' to { name: partcad, tokensKey: tokens }. To try it on a cluster of your own, 'firstToken.acceptInLog: true' has it the other way.
{{- end }}

{{/* How a probe asks: by TLS where the server serves it. */}}
{{- define "partcad-server.probe" -}}
port: http
{{- if .Values.tls.existingSecret }}
scheme: HTTPS
{{- end }}
{{- end }}
