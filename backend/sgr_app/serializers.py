from rest_framework import serializers
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.utils import timezone
from sgr_app.services.evidencias import metadatos_archivo_evidencia, validar_archivo_evidencia
from sgr_app.services.reglas_matriz import errores_reglas_ingreso
from sgr_app.models import (
    Usuario, Delegacion, Cargo, PeriodoMedicion, CatalogoServicio,
    ItemMedicion, CompromisoAgenda, Actividad, Evidencia, CasoSocial, AtencionSocial, RegistroAuditoria,
    Area, Solicitante, TipoAtencionSocial, SubatencionSocial,
    OrganizacionComunitaria, RegistroTuboTrabajo, CartaSeguimiento,
    Rol, TipoActividad, ConceptoAjuste, AjusteIncentivo, Permiso,
)
from sgr_app.validators import (
    normalizar_telefono_chileno,
    normalize_chilean_phone,
    normalize_chilean_rut,
    validate_chilean_rut,
)


def ve_datos_sensibles(request):
    """Solo el perfil Administrador recibe datos personales por la API.

    El resultado se guarda en la petición: en un listado se consulta una vez.
    """
    if request is None:
        return True  # Uso interno (sin petición): no hay a quién ocultarle nada.
    if not hasattr(request, '_sgr_ve_datos_sensibles'):
        usuario = getattr(request, 'user', None)
        request._sgr_ve_datos_sensibles = bool(
            usuario
            and usuario.is_authenticated
            and (usuario.is_superuser or usuario.es_admin())
        )
    return request._sgr_ve_datos_sensibles


class OcultarCamposSensiblesMixin:
    """Quita de la respuesta los `campos_sensibles` si quien consulta no es Administrador.

    Los campos se siguen aceptando al escribir (por ejemplo, el teléfono de
    contacto al registrar una actividad); solo se omiten al responder.
    """

    campos_sensibles = ()

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not ve_datos_sensibles(self.context.get('request')):
            for campo in self.campos_sensibles:
                data.pop(campo, None)
        return data


class DelegacionSerializer(serializers.ModelSerializer):
    """Delegación municipal. Teléfono y correo son datos institucionales públicos."""

    class Meta:
        model = Delegacion
        fields = [
            'id', 'nombre', 'codigo', 'direccion', 'telefono', 'email', 'activo', 'ambito',
            'creado_en',
        ]
        read_only_fields = ['id', 'creado_en']
        extra_kwargs = {
            'codigo': {'help_text': 'Código corto único, por ejemplo "CEN".'},
            'activo': {'help_text': 'False = delegación dada de baja (se conserva su historial).'},
        }

    def validate_nombre(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError('El nombre es obligatorio.')
        return value

    def validate_codigo(self, value):
        value = value.strip().upper()
        if not value:
            raise serializers.ValidationError('El código es obligatorio.')
        return value

    def validate_telefono(self, value):
        # Mismo criterio que el mantenedor web: fijo o celular, con o sin +56.
        try:
            return normalizar_telefono_chileno(value) or None
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc


class CargoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Cargo
        fields = [
            'id', 'codigo', 'nombre', 'descripcion', 'activo', 'area',
        ]


class UsuarioSerializer(OcultarCamposSensiblesMixin, serializers.ModelSerializer):
    """Funcionario municipal (mantenedor de funcionarios).

    - La contraseña nunca se recibe ni se entrega. Al crear un funcionario su
      clave inicial es el RUN sin puntos ni guion y debe cambiarla en la web
      dentro de 10 minutos (igual que en el mantenedor web).
    - Correo, teléfono, RUN y estado de 2FA solo se muestran al Administrador.
    """

    campos_sensibles = ('email', 'telefono', 'rut_anonimizado', 'requires_2fa')

    email = serializers.EmailField(
        required=False, allow_blank=True, max_length=254,
        help_text='Correo institucional; también es el nombre de usuario. Solo visible para Administrador.',
    )
    telefono = serializers.CharField(
        required=False, allow_blank=True, allow_null=True,
        help_text='Móvil chileno (+569XXXXXXXX). Solo visible para Administrador.',
    )
    rut_anonimizado = serializers.CharField(
        required=False, allow_blank=True, allow_null=True,
        help_text='RUN con puntos y guion (12.345.678-5). Solo visible para Administrador.',
    )
    cargo = serializers.PrimaryKeyRelatedField(
        queryset=Cargo.objects.filter(activo=True), required=False, allow_null=True,
    )
    delegacion = serializers.PrimaryKeyRelatedField(
        queryset=Delegacion.objects.filter(activo=True), required=False, allow_null=True,
    )
    area_entidad = serializers.PrimaryKeyRelatedField(
        queryset=Area.objects.filter(estado=True), required=False, allow_null=True,
    )
    cargo_nombre = serializers.ReadOnlyField(source='cargo.nombre')
    delegacion_nombre = serializers.ReadOnlyField(source='delegacion.nombre')
    delegacion_codigo = serializers.ReadOnlyField(source='delegacion.codigo')
    roles = serializers.StringRelatedField(many=True, read_only=True)
    es_delegado = serializers.ReadOnlyField()

    class Meta:
        model = Usuario
        fields = [
            'id', 'username', 'first_name', 'last_name', 'email', 'rol', 'roles', 'es_delegado',
            'area_entidad', 'cargo', 'cargo_nombre', 'delegacion', 'delegacion_nombre',
            'delegacion_codigo', 'telefono', 'rut_anonimizado', 'requires_2fa', 'is_active'
        ]
        # username se deriva del correo; requires_2fa solo lo cambia el propio
        # usuario desde la web (necesita su app autenticadora).
        read_only_fields = ['id', 'username', 'requires_2fa']

    CAMPOS_OBLIGATORIOS_AL_CREAR = ('email', 'rut_anonimizado', 'first_name', 'last_name')

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if self.instance is None:
            faltantes = {
                campo: 'Este campo es obligatorio para crear un funcionario.'
                for campo in self.CAMPOS_OBLIGATORIOS_AL_CREAR
                if not (attrs.get(campo) or '').strip()
            }
            if faltantes:
                raise serializers.ValidationError(faltantes)
        role = attrs.get('rol', getattr(self.instance, 'rol', None))
        delegation = attrs.get(
            'delegacion',
            getattr(self.instance, 'delegacion', None),
        )
        if role == Usuario.Rol.DELEGADO and not delegation:
            raise serializers.ValidationError({
                'delegacion': 'El rol Delegado requiere una delegación asignada.',
            })
        return attrs

    def validate_rut_anonimizado(self, value):
        if not value:
            return value
        try:
            validate_chilean_rut(value)  # Exige el formato 12.345.678-5.
            run = normalize_chilean_rut(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc
        duplicados = Usuario.objects.filter(rut_anonimizado__iexact=run)
        if self.instance is not None:
            duplicados = duplicados.exclude(pk=self.instance.pk)
        if duplicados.exists():
            raise serializers.ValidationError('Ya existe un funcionario con ese RUN.')
        return run

    def validate_telefono(self, value):
        if not value:
            return ''
        try:
            return normalize_chilean_phone(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate_email(self, value):
        correo = value.strip().lower()
        if not correo:
            return correo
        duplicados = Usuario.objects.filter(Q(email__iexact=correo) | Q(username__iexact=correo))
        if self.instance is not None:
            duplicados = duplicados.exclude(pk=self.instance.pk)
        if duplicados.exists():
            raise serializers.ValidationError('Ya existe un usuario con ese correo.')
        return correo

    def create(self, validated_data):
        from datetime import timedelta

        funcionario = Usuario(**validated_data)
        funcionario.username = validated_data['email']
        run_inicial = validated_data['rut_anonimizado'].replace('.', '').replace('-', '')
        funcionario.set_password(run_inicial)
        funcionario.must_change_password = True
        funcionario.initial_login_expires_at = timezone.now() + timedelta(minutes=10)
        try:
            funcionario.save()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict) from exc
        return funcionario

    def update(self, instance, validated_data):
        # Igual que el mantenedor web: el correo es el nombre de usuario.
        if validated_data.get('email'):
            instance.username = validated_data['email']
        try:
            return super().update(instance, validated_data)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict) from exc


class PeriodoMedicionSerializer(serializers.ModelSerializer):
    # Brecha 5: nombres heredados de solo lectura (las columnas se eliminaron).
    umbral_verde = serializers.FloatField(source='umbral_semaforo_verde', read_only=True)
    umbral_ambar = serializers.FloatField(source='umbral_semaforo_ambar', read_only=True)

    class Meta:
        model = PeriodoMedicion
        fields = [
            'id', 'nombre', 'anio', 'trimestre', 'fecha_inicio', 'fecha_termino',
            'dias_computables', 'cerrado', 'estado', 'umbral_verde', 'umbral_ambar',
            'umbral_semaforo_verde', 'umbral_semaforo_ambar', 'umbral_colectivo',
            'tope_cumplimiento', 'version_de_parametro', 'version_cierre', 'cerrado_en',
            'creado_en',
        ]


class CatalogoServicioSerializer(serializers.ModelSerializer):
    class Meta:
        model = CatalogoServicio
        fields = [
            'id', 'codigo', 'nombre', 'area', 'activo', 'area_ref',
        ]


class ItemMedicionSerializer(serializers.ModelSerializer):
    cargo_nombre = serializers.ReadOnlyField(source='cargo.nombre')
    periodo_nombre = serializers.ReadOnlyField(source='periodo.nombre')

    class Meta:
        model = ItemMedicion
        fields = [
            'id', 'cargo_nombre', 'periodo_nombre', 'nombre_item', 'descripcion',
            'tipo_unidad', 'meta_cuantitativa', 'ponderador', 'unidad_medida',
            'medir_compromisos', 'modo_calculo', 'activo', 'cargo', 'periodo',
        ]


class EvidenciaSerializer(serializers.ModelSerializer):
    verificador_nombre = serializers.CharField(source='verificador.get_full_name', read_only=True)
    subido_por_nombre = serializers.CharField(source='subido_por.get_full_name', read_only=True)

    class Meta:
        model = Evidencia
        fields = [
            'id', 'actividad', 'codigo_verificador', 'archivo_foto', 'url_foto_simulada',
            'hash_sha256', 'estado', 'verificador', 'verificador_nombre',
            'fecha_validacion', 'observacion', 'fecha_subida', 'metadatos',
            'subido_por', 'subido_por_nombre', 'archivos_deshabilitados_en',
        ]
        read_only_fields = [
            'id', 'codigo_verificador', 'hash_sha256', 'fecha_subida',
            'estado', 'verificador', 'fecha_validacion',
            'metadatos', 'subido_por', 'subido_por_nombre', 'archivos_deshabilitados_en',
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if instance.archivos_deshabilitados_en:
            # Retención vencida: el archivo se conserva, pero ya no se entrega su enlace.
            data['archivo_foto'] = None
        return data

    def validate(self, attrs):
        actividad = attrs.get('actividad')
        if self.instance is None and actividad and actividad.anulada:
            raise serializers.ValidationError({
                'actividad': 'No se puede asociar evidencia a una actividad anulada.'
            })
        if self.instance is None and actividad and Evidencia.objects.filter(
            actividad=actividad,
            estado=Evidencia.Estado.APROBADA,
        ).exists():
            raise serializers.ValidationError({
                'actividad': 'La actividad está cerrada porque ya tiene una evidencia aprobada.'
            })
        archivo = attrs.get('archivo_foto')
        if archivo:
            try:
                validar_archivo_evidencia(archivo)
            except DjangoValidationError as exc:
                raise serializers.ValidationError({'archivo_foto': exc.messages}) from exc
        return attrs

    def create(self, validated_data):
        request = self.context.get('request')
        subido_por = request.user if request else None
        archivos = [validated_data['archivo_foto']] if validated_data.get('archivo_foto') else []
        if archivos:
            validated_data['metadatos'] = {
                'archivos': [
                    metadatos_archivo_evidencia(archivo, subido_por)
                    for archivo in archivos
                ]
            }
            validated_data['subido_por'] = subido_por
        return super().create(validated_data)

    def update(self, instance, validated_data):
        request = self.context.get('request')
        subido_por = request.user if request else None
        archivos = [validated_data['archivo_foto']] if validated_data.get('archivo_foto') else []
        if archivos:
            instance.metadatos = {
                'archivos': [
                    metadatos_archivo_evidencia(archivo, subido_por)
                    for archivo in archivos
                ]
            }
            instance.subido_por = subido_por
        return super().update(instance, validated_data)


class CompromisoAgendaSerializer(serializers.ModelSerializer):
    territorio = serializers.CharField(required=True, allow_blank=False)
    area_apoyo = serializers.CharField(required=True, allow_blank=False)
    fecha_compromiso = serializers.DateField(required=False)
    fecha_comprometida = serializers.DateField(required=False)
    observaciones = serializers.CharField(source='observacion', read_only=True, allow_null=True)
    delegacion_nombre = serializers.ReadOnlyField(source='delegacion.nombre')
    delegacion_codigo = serializers.ReadOnlyField(source='delegacion.codigo')
    responsable_nombre = serializers.CharField(source='responsable.get_full_name', read_only=True)

    class Meta:
        model = CompromisoAgenda
        fields = [
            'id', 'territorio', 'area_apoyo', 'fecha_compromiso', 'fecha_comprometida',
            'delegacion_nombre', 'delegacion_codigo', 'responsable_nombre', 'origen',
            'solicitante', 'fecha_registro', 'descripcion', 'estado', 'observacion',
            'observaciones', 'actualizado_en', 'fecha_realizacion', 'delegacion',
            'responsable', 'actividad', 'creado_por',
        ]
        # El autor y el estado los define el servidor, no quien llama a la API.
        # `observaciones` y `fecha_compromiso` son nombres heredados (brecha 5):
        # se siguen entregando por compatibilidad y reflejan las columnas vigentes.
        read_only_fields = ('estado', 'fecha_realizacion', 'creado_por', 'observaciones')

    def validate(self, attrs):
        attrs = super().validate(attrs)
        fecha = attrs.get(
            'fecha_comprometida',
            attrs.get(
                'fecha_compromiso',
                getattr(
                    self.instance,
                    'fecha_comprometida',
                    getattr(self.instance, 'fecha_compromiso', None),
                ),
            ),
        )
        if not fecha:
            raise serializers.ValidationError({
                'fecha_comprometida': 'La fecha comprometida es obligatoria.'
            })
        if fecha <= timezone.localdate():
            raise serializers.ValidationError({
                'fecha_comprometida': 'La fecha comprometida debe ser posterior a hoy.'
            })
        delegacion = attrs.get(
            'delegacion',
            getattr(self.instance, 'delegacion', None),
        )
        responsable = attrs.get(
            'responsable',
            getattr(self.instance, 'responsable', None),
        )
        if delegacion and responsable and responsable.delegacion_id != delegacion.pk:
            raise serializers.ValidationError({
                'responsable': 'El responsable debe pertenecer a la delegación seleccionada.'
            })
        actividad = attrs.get(
            'actividad',
            getattr(self.instance, 'actividad', None),
        )
        if actividad and fecha < actividad.fecha_actividad:
            raise serializers.ValidationError({
                'fecha_comprometida': (
                    'La fecha comprometida no puede ser anterior a la fecha de la actividad.'
                )
            })
        if actividad:
            if actividad.anulada:
                raise serializers.ValidationError({
                    'actividad': 'No se puede asociar un compromiso a una actividad anulada.'
                })
            if delegacion and actividad.delegacion_id != delegacion.pk:
                raise serializers.ValidationError({
                    'actividad': 'La actividad debe pertenecer a la delegación seleccionada.'
                })
            actividades_vinculadas = CompromisoAgenda.objects.filter(
                actividad=actividad,
            )
            if self.instance:
                actividades_vinculadas = actividades_vinculadas.exclude(
                    pk=self.instance.pk,
                )
            if actividades_vinculadas.exists():
                raise serializers.ValidationError({
                    'actividad': 'La actividad ya está vinculada a otro compromiso.'
                })
        return attrs

    @staticmethod
    def _fecha_vigente(validated_data):
        # La API acepta el nombre heredado `fecha_compromiso`; se guarda en la vigente.
        heredada = validated_data.pop('fecha_compromiso', None)
        fecha = validated_data.get('fecha_comprometida') or heredada
        if fecha:
            validated_data['fecha_comprometida'] = fecha
        return validated_data

    def create(self, validated_data):
        return super().create(self._fecha_vigente(validated_data))

    def update(self, instance, validated_data):
        return super().update(instance, self._fecha_vigente(validated_data))

class ActividadSerializer(OcultarCamposSensiblesMixin, serializers.ModelSerializer):
    """Registro de actividad (transacción principal del negocio).

    El teléfono del vecino atendido se exige al registrar, pero solo el
    Administrador lo recibe en las respuestas.
    """

    campos_sensibles = ('contacto_telefono',)

    actividad_solicitud = serializers.CharField(required=True, allow_blank=False)
    accion_ejecutada = serializers.CharField(required=True, allow_blank=False)
    direccion = serializers.CharField(required=True, allow_blank=False)
    contacto_nombre = serializers.CharField(required=True, allow_blank=False)
    contacto_telefono = serializers.CharField(
        required=True, allow_blank=False, allow_null=False,
        help_text='Teléfono del vecino atendido. Se registra siempre; solo el Administrador lo ve en las respuestas.',
    )
    codigo_registro = serializers.ReadOnlyField()
    funcionario_nombre = serializers.CharField(source='funcionario.get_full_name', read_only=True)
    delegacion_nombre = serializers.ReadOnlyField(source='delegacion.nombre')
    delegacion_codigo = serializers.ReadOnlyField(source='delegacion.codigo')
    item_nombre = serializers.ReadOnlyField(source='item_medicion.nombre_item')
    evidencia = EvidenciaSerializer(read_only=True)

    class Meta:
        model = Actividad
        fields = [
            'id', 'codigo_registro', 'fecha_registro', 'fecha_actividad',
            'anulada', 'anulada_en', 'anulada_por', 'motivo_anulacion',
            'funcionario', 'funcionario_nombre',
            'delegacion', 'delegacion_nombre', 'delegacion_codigo', 'item_medicion', 'item_nombre',
            'catalogo_servicio', 'catalogo_servicio_nombre', 'catalogo_servicio_area',
            'tipo_actividad', 'tipo_actividad_nombre', 'tipo_actividad_area',
            'actividad_solicitud', 'accion_ejecutada', 'direccion',
            'contacto_nombre', 'contacto_telefono', 'latitud', 'longitud',
            'compromiso_agenda', 'actividad_origen', 'evidencia', 'creado_en', 'actualizado_en'
        ]
        read_only_fields = [
            'id',
            'codigo_registro',
            'fecha_registro',
            'anulada',
            'anulada_en',
            'anulada_por',
            'motivo_anulacion',
            'catalogo_servicio_nombre',
            'catalogo_servicio_area',
            'tipo_actividad_nombre',
            'tipo_actividad_area',
            'actividad_origen',
            'creado_en',
            'actualizado_en',
        ]

    def validate_contacto_telefono(self, value):
        if not value:
            raise serializers.ValidationError('El teléfono de contacto es obligatorio.')
        try:
            return normalize_chilean_phone(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate(self, attrs):
        errors = {}
        fecha_actividad = attrs.get(
            'fecha_actividad',
            self.instance.fecha_actividad if self.instance else None,
        )
        item_medicion = attrs.get(
            'item_medicion',
            self.instance.item_medicion if self.instance else None,
        )
        tipo_actividad = attrs.get(
            'tipo_actividad',
            self.instance.tipo_actividad if self.instance else None,
        )
        funcionario = attrs.get(
            'funcionario',
            self.instance.funcionario if self.instance else None,
        )
        catalogo_servicio = attrs.get(
            'catalogo_servicio',
            self.instance.catalogo_servicio if self.instance else None,
        )
        tipo_actividad_cambiado = (
            self.instance is None
            or 'tipo_actividad' in attrs
            or 'funcionario' in attrs
        )
        item_context_changed = (
            self.instance is None
            or 'item_medicion' in attrs
            or 'fecha_actividad' in attrs
            or 'funcionario' in attrs
        )

        if fecha_actividad and fecha_actividad > timezone.localdate():
            errors['fecha_actividad'] = 'La fecha de actividad no puede ser futura.'

        if item_context_changed:
            items_vigentes = ItemMedicion.objects.none()
            if funcionario and funcionario.cargo_id and fecha_actividad:
                items_vigentes = ItemMedicion.objects.filter(
                    cargo_id=funcionario.cargo_id,
                    activo=True,
                    periodo__fecha_inicio__lte=fecha_actividad,
                    periodo__fecha_termino__gte=fecha_actividad,
                )

            if items_vigentes.exists() and not item_medicion:
                errors['item_medicion'] = (
                    'Selecciona un ítem vigente para el cargo y período del funcionario.'
                )
            elif item_medicion and not items_vigentes.filter(pk=item_medicion.pk).exists():
                errors['item_medicion'] = (
                    'El ítem debe estar activo y corresponder al cargo y período de la actividad.'
                )

        tipos_area = TipoActividad.objects.none()
        if funcionario and funcionario.area_entidad_id:
            tipos_area = TipoActividad.objects.filter(
                area_id=funcionario.area_entidad_id,
                activo=True,
                area__estado=True,
            )
        if tipo_actividad_cambiado and tipos_area.exists() and not tipo_actividad:
            errors['tipo_actividad'] = (
                'Selecciona un tipo de actividad vigente para el área del funcionario.'
            )
        if tipo_actividad and tipo_actividad_cambiado:
            if not tipo_actividad.activo or not tipo_actividad.area.estado:
                errors['tipo_actividad'] = 'El tipo de actividad seleccionado está inactivo.'
            if (
                funcionario
                and funcionario.area_entidad_id
                and tipo_actividad.area_id != funcionario.area_entidad_id
            ):
                errors['tipo_actividad'] = 'El tipo de actividad no pertenece al área del funcionario.'
        if catalogo_servicio:
            if not catalogo_servicio.activo:
                errors['catalogo_servicio'] = 'El servicio seleccionado está inactivo.'
            if (
                funcionario
                and funcionario.area_entidad_id
                and catalogo_servicio.area_ref_id != funcionario.area_entidad_id
            ):
                errors['catalogo_servicio'] = (
                    'El servicio no pertenece al área del funcionario.'
                )
            if (
                tipo_actividad
                and catalogo_servicio.area_ref_id != tipo_actividad.area_id
            ):
                errors['catalogo_servicio'] = (
                    'El servicio debe pertenecer al área del tipo de actividad.'
                )
        # Nuevo Requerimientos oct. 2026: cierre semanal y máximo diario.
        fecha_o_funcionario_cambiado = (
            self.instance is None
            or 'fecha_actividad' in attrs
            or 'funcionario' in attrs
        )
        if fecha_actividad and fecha_o_funcionario_cambiado and 'fecha_actividad' not in errors:
            errors.update(errores_reglas_ingreso(
                funcionario,
                fecha_actividad,
                excluir_pk=self.instance.pk if self.instance else None,
            ))
        if errors:
            raise serializers.ValidationError(errors)
        return attrs


class AtencionSocialSerializer(serializers.ModelSerializer):
    funcionario = serializers.PrimaryKeyRelatedField(read_only=True)
    funcionario_nombre = serializers.CharField(source='funcionario.get_full_name', read_only=True)
    tipo_atencion_area = serializers.ReadOnlyField()
    subatencion = serializers.ReadOnlyField()
    tipo_atencion = serializers.CharField(
        required=False,
        max_length=100,
    )

    class Meta:
        model = AtencionSocial
        fields = [
            'id', 'funcionario', 'funcionario_nombre', 'tipo_atencion_area', 'subatencion',
            'tipo_atencion', 'etapa', 'fecha', 'fecha_visita_programada', 'fecha_visita',
            'fecha_entrega_beneficio', 'detalle', 'resultado', 'caso',
            'tipo_atencion_catalogo', 'subatencion_catalogo',
        ]

    def validate(self, attrs):
        etapa = attrs.get(
            'etapa',
            self.instance.etapa if self.instance else None,
        )
        fecha_fields = {
            1: ('fecha_visita_programada', 'La fecha programada de visita'),
            2: ('fecha_visita', 'La fecha de visita realizada'),
            3: ('fecha_entrega_beneficio', 'La fecha de entrega del beneficio'),
        }
        if etapa not in fecha_fields:
            raise serializers.ValidationError({'etapa': 'Selecciona una etapa válida.'})
        fecha_field, label = fecha_fields[etapa]
        fecha = attrs.get(
            fecha_field,
            getattr(self.instance, fecha_field, None)
            if self.instance
            else None,
        )
        if not fecha:
            raise serializers.ValidationError({
                fecha_field: f'{label} es obligatoria para esta gestión.'
            })
        today = timezone.localdate()
        if etapa == 1 and fecha < today:
            raise serializers.ValidationError({
                fecha_field: 'La fecha programada de visita no puede ser anterior a hoy.'
            })
        if etapa in (2, 3) and fecha > today:
            raise serializers.ValidationError({
                fecha_field: 'La fecha de una gestión realizada no puede ser futura.'
            })
        tipo_atencion = attrs.get(
            'tipo_atencion_catalogo',
            self.instance.tipo_atencion_catalogo if self.instance else None,
        )
        funcionario = attrs.get(
            'funcionario',
            self.instance.funcionario if self.instance else None,
        )
        subatencion = attrs.get(
            'subatencion_catalogo',
            self.instance.subatencion_catalogo if self.instance else None,
        )
        tipo_atencion_cambiado = (
            self.instance is None
            or attrs.get('tipo_atencion_catalogo') not in (None, tipo_atencion)
        )
        if tipo_atencion and tipo_atencion_cambiado and (
            not tipo_atencion.activo or not tipo_atencion.area.estado
        ):
            raise serializers.ValidationError({
                'tipo_atencion_catalogo': 'El tipo de atención seleccionado está inactivo.'
            })
        if (
            tipo_atencion
            and tipo_atencion_cambiado
            and funcionario
            and funcionario.area_entidad_id
            and tipo_atencion.area_id != funcionario.area_entidad_id
        ):
            raise serializers.ValidationError({
                'tipo_atencion_catalogo': (
                    'El tipo de atención no pertenece al área del funcionario.'
                )
            })
        subatencion_cambiada = (
            self.instance is None
            or attrs.get('subatencion_catalogo') not in (None, subatencion)
        )
        if subatencion and subatencion_cambiada:
            if not subatencion.activo:
                raise serializers.ValidationError({
                    'subatencion_catalogo': 'La subatención seleccionada está inactiva.'
                })
            if not tipo_atencion or subatencion.tipo_atencion_id != tipo_atencion.pk:
                raise serializers.ValidationError({
                    'subatencion_catalogo': (
                        'La subatención debe pertenecer al tipo de atención seleccionado.'
                    )
                })
        if not (attrs.get('tipo_atencion') or tipo_atencion):
            raise serializers.ValidationError({
                'tipo_atencion': 'El tipo de atención es obligatorio.'
            })
        caso = attrs.get('caso', self.instance.caso if self.instance else None)
        if self.instance is None and caso:
            if caso.cerrado:
                raise serializers.ValidationError({
                    'caso': 'No se pueden registrar gestiones en un caso cerrado.'
                })
            siguiente_etapa = (
                caso.atenciones.order_by('-etapa')
                .values_list('etapa', flat=True)
                .first()
                or 0
            ) + 1
            if siguiente_etapa > 3:
                raise serializers.ValidationError({
                    'caso': 'El caso ya tiene el máximo de tres gestiones.'
                })
            if etapa != siguiente_etapa:
                raise serializers.ValidationError({
                    'etapa': f'La siguiente gestión disponible es la etapa {siguiente_etapa}.'
                })
        return attrs

    def create(self, validated_data):
        caso = validated_data.pop('caso')
        funcionario = validated_data.pop('funcionario', None)
        if funcionario is None:
            request = self.context.get('request')
            funcionario = getattr(request, 'user', None)
        if funcionario is None or not funcionario.is_authenticated:
            raise serializers.ValidationError({
                'funcionario': 'El funcionario debe provenir de un usuario autenticado.'
            })
        etapa = validated_data.pop('etapa')
        fecha_por_etapa = {
            1: 'fecha_visita_programada',
            2: 'fecha_visita',
            3: 'fecha_entrega_beneficio',
        }
        fecha = validated_data.pop(fecha_por_etapa[etapa])
        for field in fecha_por_etapa.values():
            validated_data.pop(field, None)
        tipo_atencion_catalogo = validated_data.pop(
            'tipo_atencion_catalogo',
            None,
        )
        subatencion_catalogo = validated_data.pop(
            'subatencion_catalogo',
            None,
        )
        tipo_atencion = validated_data.pop('tipo_atencion', '')
        return caso.registrar_atencion(
            funcionario=funcionario,
            tipo_atencion=tipo_atencion,
            detalle=validated_data.pop('detalle'),
            resultado=validated_data.pop('resultado'),
            fecha_gestion=fecha,
            tipo_atencion_catalogo=tipo_atencion_catalogo,
            subatencion_catalogo=subatencion_catalogo,
        )


class CasoSocialSerializer(serializers.ModelSerializer):
    delegacion_nombre = serializers.ReadOnlyField(source='delegacion.nombre')
    atenciones = AtencionSocialSerializer(many=True, read_only=True)

    class Meta:
        model = CasoSocial
        fields = [
            'id', 'delegacion_nombre', 'atenciones', 'codigo_caso', 'persona_anonimizada',
            'persona_clave', 'fecha_apertura', 'cerrado', 'delegacion',
        ]

    def validate(self, attrs):
        for field_name, label in (
            ('codigo_caso', 'El código del caso'),
            ('persona_anonimizada', 'La identificación anonimizada'),
        ):
            value = attrs.get(field_name, getattr(self.instance, field_name, '') if self.instance else '')
            if not value or not value.strip():
                raise serializers.ValidationError({field_name: f'{label} es obligatorio.'})
            attrs[field_name] = value.strip()
        return attrs


class RegistroAuditoriaSerializer(serializers.ModelSerializer):
    usuario_nombre = serializers.CharField(source='usuario.get_full_name', read_only=True)

    class Meta:
        model = RegistroAuditoria
        fields = [
            'id', 'usuario_nombre', 'evento', 'accion', 'fecha_auditoria', 'fecha', 'entidad',
            'identificador', 'identificador_registro', 'valor_anterior', 'valor_nuevo',
            'ip_origen', 'funcionario', 'usuario',
        ]


# =============================================================================
# API de consulta (solo lectura): catálogos y datos importados de los Excel
# =============================================================================
class AreaSerializer(serializers.ModelSerializer):
    class Meta:
        model = Area
        fields = ['id', 'nombre', 'descripcion', 'estado']


class TipoAtencionSocialSerializer(serializers.ModelSerializer):
    area_nombre = serializers.ReadOnlyField(source='area.nombre')

    class Meta:
        model = TipoAtencionSocial
        fields = ['id', 'area', 'area_nombre', 'nombre', 'descripcion', 'activo']


class SubatencionSocialSerializer(serializers.ModelSerializer):
    tipo_atencion_nombre = serializers.ReadOnlyField(source='tipo_atencion.nombre')

    class Meta:
        model = SubatencionSocial
        fields = ['id', 'tipo_atencion', 'tipo_atencion_nombre', 'nombre', 'descripcion', 'activo']


class SolicitanteSerializer(serializers.ModelSerializer):
    """Sin RUN, teléfono ni correo: la API de consulta no expone datos de contacto personales."""
    nombre_completo = serializers.SerializerMethodField()

    class Meta:
        model = Solicitante
        fields = ['id', 'nombre', 'apellido', 'nombre_completo', 'tipo_solicitante', 'direccion', 'estado']

    def get_nombre_completo(self, obj) -> str:
        return str(obj)


class OrganizacionComunitariaSerializer(serializers.ModelSerializer):
    delegacion_nombre = serializers.ReadOnlyField(source='delegacion.nombre', default=None)

    class Meta:
        model = OrganizacionComunitaria
        fields = [
            'id', 'nombre', 'tipo', 'estado', 'vigencia_directiva_hasta',
            'domicilio_legal', 'territorio', 'delegacion', 'delegacion_nombre',
            'socios_activos', 'fecha_constitucion', 'numero_registro_pj', 'fecha_inscripcion_registro',
            'registro_dir', 'fila_origen', 'observacion_importacion',
        ]


class RegistroTuboTrabajoSerializer(serializers.ModelSerializer):
    delegacion_nombre = serializers.ReadOnlyField(source='delegacion.nombre', default=None)

    class Meta:
        model = RegistroTuboTrabajo
        fields = [
            'id', 'hoja', 'fila_origen', 'numero', 'fecha_solicitud', 'actividad', 'interno_externo',
            'solicitante', 'territorio', 'delegacion', 'delegacion_nombre', 'responsable',
            'fecha_compromiso', 'area_apoyo', 'avance_observaciones', 'estatus',
            'codigo_verificacion_foto', 'observacion_importacion',
        ]


class CartaSeguimientoSerializer(serializers.ModelSerializer):
    class Meta:
        model = CartaSeguimiento
        fields = [
            'id', 'hoja', 'fila_origen', 'fecha', 'numero', 'para', 'remite', 'fono_contacto',
            'actividad_tema', 'fecha_actividad', 'encargado_seguimiento', 'estado',
            'pronunciamiento', 'derivada_a', 'observacion', 'observacion_importacion',
        ]


class RolSerializer(serializers.ModelSerializer):
    # Brecha 3: la API sigue entregando la lista de códigos, que ahora sale de RolPermiso.
    permisos = serializers.ListField(
        child=serializers.CharField(max_length=40), required=False,
    )

    class Meta:
        model = Rol
        fields = ['id', 'nombre_rol', 'descripcion', 'estado', 'permisos']

    def validate_permisos(self, codigos):
        codigos = sorted({codigo.strip().upper() for codigo in codigos if codigo.strip()})
        vigentes = set(
            Permiso.objects.filter(codigo__in=codigos, activo=True).values_list('codigo', flat=True)
        )
        desconocidos = [codigo for codigo in codigos if codigo not in vigentes]
        if desconocidos:
            raise serializers.ValidationError(
                f'Permiso inexistente o no vigente: {", ".join(desconocidos)}.'
            )
        return codigos


class TipoActividadSerializer(serializers.ModelSerializer):
    area_nombre = serializers.ReadOnlyField(source='area.nombre')

    class Meta:
        model = TipoActividad
        fields = ['id', 'area', 'area_nombre', 'nombre', 'descripcion', 'activo']


class ConceptoAjusteSerializer(serializers.ModelSerializer):
    class Meta:
        model = ConceptoAjuste
        fields = ['id', 'nombre', 'naturaleza', 'activo']


class AjusteIncentivoSerializer(serializers.ModelSerializer):
    concepto_nombre = serializers.ReadOnlyField(source='concepto.nombre', default=None)
    funcionario_nombre = serializers.SerializerMethodField()
    periodo_nombre = serializers.ReadOnlyField(source='periodo.nombre', default=None)
    efecto_porcentaje = serializers.SerializerMethodField()

    class Meta:
        model = AjusteIncentivo
        fields = [
            'id', 'concepto', 'concepto_nombre', 'tipo', 'motivo', 'valor_porcentaje',
            'efecto_porcentaje', 'funcionario', 'funcionario_nombre', 'periodo', 'periodo_nombre',
            'estado', 'fecha_registro', 'registrado_por', 'aprobado_por', 'fecha_aprobacion',
            'observacion_decision',
        ]

    def get_funcionario_nombre(self, obj) -> str:
        return obj.funcionario.get_full_name() or obj.funcionario.username

    def get_efecto_porcentaje(self, obj) -> float:
        return obj.aplicar_ajuste()
