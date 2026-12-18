{{- define "freeunit.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "freeunit.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{- define "freeunit.selectorLabels" -}}
app.kubernetes.io/name: {{ include "freeunit.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{- define "freeunit.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{ include "freeunit.selectorLabels" . }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{- define "freeunit.image" -}}
{{- printf "%s:%s" .Values.image.repository (default .Chart.AppVersion .Values.image.tag) }}
{{- end }}

{{/*
The unitd options that no release has yet.  A release tag that starts with
1.37 or older cannot take them; fail at render time rather than in a
CrashLoopBackOff.  "latest-*" and other tags pass: the chart cannot tell.
*/}}
{{- define "freeunit.checkFeatures" -}}
{{- $tag := default .Chart.AppVersion .Values.image.tag }}
{{- if regexMatch "^1\\.([0-9]|[12][0-9]|3[0-7])\\." $tag }}
{{- if eq .Values.unitd.configMode "file" }}
{{- fail (printf "unitd.configMode=file needs --config (FreeUnit #994); image tag %s does not have it" $tag) }}
{{- end }}
{{- if eq .Values.unitd.pid "none" }}
{{- fail (printf "unitd.pid=none needs FreeUnit #992; image tag %s does not have it" $tag) }}
{{- end }}
{{- if eq .Values.unitd.control "none" }}
{{- fail (printf "unitd.control=none needs FreeUnit #993; image tag %s does not have it" $tag) }}
{{- end }}
{{- if hasPrefix "unix:@" .Values.unitd.control }}
{{- fail (printf "an abstract control socket needs FreeUnit 1.38.0; image tag %s does not have it" $tag) }}
{{- end }}
{{- end }}
{{- if not (has .Values.unitd.configMode (list "state" "file")) }}
{{- fail (printf "unitd.configMode must be state or file, not %s" .Values.unitd.configMode) }}
{{- end }}
{{- end }}
