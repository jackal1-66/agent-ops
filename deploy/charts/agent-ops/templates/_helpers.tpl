{{/* Labels that never change: Services and Deployments find their pods by them.
     Call with (dict "root" $ "component" "api"). */}}
{{- define "agent-ops.selector" -}}
app.kubernetes.io/name: agent-ops
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end }}

{{- define "agent-ops.labels" -}}
{{ include "agent-ops.selector" . }}
app.kubernetes.io/version: {{ .root.Values.image.tag | quote }}
app.kubernetes.io/managed-by: {{ .root.Release.Service }}
helm.sh/chart: {{ .root.Chart.Name }}-{{ .root.Chart.Version }}
{{- end }}

{{- define "agent-ops.image" -}}
{{ .Values.image.repository }}:{{ required "image.tag is required: the git commit of the image" .Values.image.tag }}
{{- end }}

{{/* No root, no extra rights, no writing into the image. The same for every pod. */}}
{{- define "agent-ops.podSecurity" -}}
serviceAccountName: {{ .Values.serviceAccountName }}
# No program here talks to the API server of Kubernetes, so none gets a key for it.
automountServiceAccountToken: false
securityContext:
  runAsNonRoot: true
  runAsUser: 10001
  runAsGroup: 10001
  fsGroup: 10001
  seccompProfile: {type: RuntimeDefault}
{{- end }}

{{- define "agent-ops.containerSecurity" -}}
securityContext:
  allowPrivilegeEscalation: false
  readOnlyRootFilesystem: true
  capabilities: {drop: [ALL]}
{{- end }}

{{/* If a node is lost, start its pods elsewhere after 30 seconds, not after 5 minutes. */}}
{{- define "agent-ops.tolerations" -}}
tolerations:
  {{- range list "not-ready" "unreachable" }}
  - {key: node.kubernetes.io/{{ . }}, operator: Exists, effect: NoExecute, tolerationSeconds: 30}
  {{- end }}
{{- end }}

{{/* Prefer different nodes for the copies of one component. */}}
{{- define "agent-ops.spread" -}}
topologySpreadConstraints:
  - maxSkew: 1
    topologyKey: kubernetes.io/hostname
    whenUnsatisfiable: ScheduleAnyway
    labelSelector:
      matchLabels: {{- include "agent-ops.selector" . | nindent 8 }}
{{- end }}
