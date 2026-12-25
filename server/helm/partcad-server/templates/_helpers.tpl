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
{{- toYaml $whole }}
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
