{{- define "pdp.fullname" -}}
{{- if contains .Chart.Name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "pdp.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
app.kubernetes.io/part-of: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}

{{- define "pdp.selectorLabels" -}}
app.kubernetes.io/name: {{ .component }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
{{- end -}}

{{- define "pdp.image" -}}
{{- printf "%s:%s" .image.repository (default .root.Chart.AppVersion .image.tag) -}}
{{- end -}}

{{- define "pdp.spicedbEndpoint" -}}
{{- if .Values.spicedb.enabled -}}
{{- printf "%s-spicedb:50051" (include "pdp.fullname" .) -}}
{{- else -}}
{{- required "spicedb.endpoint is required when spicedb.enabled=false" .Values.spicedb.endpoint -}}
{{- end -}}
{{- end -}}

{{- define "pdp.backendEnv" -}}
envFrom:
  - configMapRef:
      name: {{ include "pdp.fullname" . }}-backend
  - secretRef:
      name: {{ .Values.secrets.name }}
{{- end -}}

{{/* Common spec for migration hook Jobs */}}
{{- define "pdp.hookJobSpec" -}}
backoffLimit: {{ .root.Values.migrations.backoffLimit }}
ttlSecondsAfterFinished: 86400
template:
  spec:
    restartPolicy: Never
    {{- with .root.Values.imagePullSecrets }}
    imagePullSecrets:
      {{- toYaml . | nindent 6 }}
    {{- end }}
    securityContext:
      {{- toYaml .root.Values.podSecurityContext | nindent 6 }}
    containers:
      - name: {{ .name }}
        image: {{ .image }}
        args: {{ toJson .args }}
        env:
          {{- toYaml .env | nindent 10 }}
        securityContext:
          {{- toYaml .root.Values.containerSecurityContext | nindent 10 }}
{{- end -}}

{{/* SpiceDB backed by PostgreSQL; credentials come from the Secret */}}
{{- define "pdp.spicedbEnv" -}}
- name: SPICEDB_DATASTORE_ENGINE
  value: postgres
- name: SPICEDB_DATASTORE_CONN_URI
  valueFrom:
    secretKeyRef:
      name: {{ .Values.secrets.name }}
      key: SPICEDB_DATASTORE_CONN_URI
- name: SPICEDB_GRPC_PRESHARED_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.secrets.name }}
      key: SPICEDB_PRESHARED_KEY
{{- end -}}
