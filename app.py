from flask import Flask, render_template, request, redirect, url_for
import pandas as pd
import gspread
from oauth2client.service_account import ServiceAccountCredentials
import os
import math
import random
import webbrowser
import threading
import time
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from datetime import datetime, timedelta

app = Flask(__name__)
SHEET_NAME = "CerdoLlanos_Lotes"

# Cache global en memoria para persistencia durante la sesión
CACHE_DF = None
CHECKLIST_LOGS = {}  # { "LoteID_YYYY-MM-DD": { "checks": 4, "level": 4, "agua": True, "alimento_kg": 2.8, ... } }

def inicializar_datos_prueba():
    return pd.DataFrame({
        "id_lote": ["Lote-A1", "Lote-B2", "Lote-C3"],
        "nombre_lote": ["Camada Inicial Norte", "Engorde Galpón 2", "Recría Sur"],
        "cantidad_animales": [45, 120, 80],
        "dia_actual": [30, 65, 15],
        "peso_promedio": [12.5, 38.0, 7.2],
        "peso_esperado": [13.0, 37.5, 7.5],
        "estado_sanitario": ["Normal", "Control de Temperatura", "Óptimo"],
        "alerta_riesgo": [0, 1, 0], # 0: Verde, 1: Amarillo, 2: Rojo
        "ultimo_horario_check": ["08:30 - Suministro de agua y alimento OK", "12:00 - Revisión de alimento y ventilación nocturna", "09:15 - Vacunación completada"],
        "problemas": ["Ninguno", "Variación leve de temperatura nocturna impactando ingesta", "Ninguno"],
        "pros": ["Excelente ganancia diaria (+0.48kg/día)", "Buen consumo de alimento estandarizado", "Ciclo estable y uniforme"]
    })

def obtener_datos():
    global CACHE_DF
    if CACHE_DF is not None:
        return CACHE_DF.copy()
        
    try:
        scope = ["https://spreadsheets.google.com/feeds", "https://www.googleapis.com/auth/drive"]
        creds = ServiceAccountCredentials.from_json_keyfile_name("credentials.json", scope)
        client = gspread.authorize(creds)
        sheet = client.open(SHEET_NAME).sheet1
        data = sheet.get_all_records()
        df = pd.DataFrame(data)
        if df.empty:
            raise Exception("Vacío")
        df["cantidad_animales"] = df["cantidad_animales"].astype(int)
        df["dia_actual"] = df["dia_actual"].astype(int)
        df["peso_promedio"] = df["peso_promedio"].astype(float)
        df["peso_esperado"] = df["peso_esperado"].astype(float)
        df["alerta_riesgo"] = df["alerta_riesgo"].astype(int)
        CACHE_DF = df
        return CACHE_DF.copy()
    except Exception:
        CACHE_DF = inicializar_datos_prueba()
        return CACHE_DF.copy()

def guardar_datos(df):
    global CACHE_DF
    CACHE_DF = df.copy()
    try:
        scope = ["https://spreadsheets.google.com/feeds", "https://www.googleapis.com/auth/drive"]
        creds = ServiceAccountCredentials.from_json_keyfile_name("credentials.json", scope)
        client = gspread.authorize(creds)
        sheet = client.open(SHEET_NAME).sheet1
        sheet.clear()
        sheet.update([df.columns.values.tolist()] + df.values.tolist())
    except Exception:
        pass

def calcular_curva_teorica(dias):
    res = []
    for d in dias:
        w = 1.5 + (105.0 - 1.5) / (1.0 + math.exp(-0.06 * (d - 50)))
        res.append(round(w, 2))
    return res

def generar_datos_grafica_general(df):
    os.makedirs('static', exist_ok=True)
    img_path = 'static/grafica_general_lotes.png'
    
    dias = list(range(0, 101, 5))
    teorica = calcular_curva_teorica(dias)
    
    if not df.empty:
        dia_corte = int(round(df["dia_actual"].mean()))
        peso_prom_actual_granja = float(df["peso_promedio"].mean())
        total_rojos = int((df["alerta_riesgo"] == 2).sum())
    else:
        dia_corte = 45
        peso_prom_actual_granja = 22.0
        total_rojos = 0
        
    dia_corte = max(5, min(95, dia_corte))
    
    dias_hist = [d for d in dias if d <= dia_corte]
    dias_fut = [d for d in dias if d >= dia_corte]
    
    real_hist = []
    for d in dias_hist:
        if d == dia_corte:
            real_hist.append(round(peso_prom_actual_granja, 2))
        else:
            ratio = d / float(dia_corte) if dia_corte > 0 else 0
            w = 1.5 + (peso_prom_actual_granja - 1.5) * (ratio ** 1.05) + math.sin(d/4.0)*0.4
            real_hist.append(round(max(1.5, w), 2))
    
    ultimo_peso = real_hist[-1]
    proj_actual = [ultimo_peso]
    proj_optima = [ultimo_peso]
    proj_riesgo = [ultimo_peso]
    
    factor_granja = 0.85 if total_rojos > 0 else 0.98
    
    for i in range(1, len(dias_fut)):
        d_prev = dias_fut[i-1]
        d_curr = dias_fut[i]
        delta_d = d_curr - d_prev
        
        gdp_base = 0.45 if d_curr < 30 else (0.75 if d_curr < 70 else 1.05)
        fluctuacion = math.sin(d_curr / 4.0) * 0.5
        
        delta_actual = (gdp_base * factor_granja + fluctuacion*0.1) * delta_d
        delta_opt = (gdp_base * 1.06 + abs(fluctuacion)*0.2) * delta_d
        delta_riesgo = (gdp_base * 0.55 - math.sin(d_curr/3.0)*0.4) * delta_d
        
        proj_actual.append(round(proj_actual[-1] + delta_actual, 2))
        proj_optima.append(round(proj_optima[-1] + delta_opt, 2))
        proj_riesgo.append(round(max(ultimo_peso, proj_riesgo[-1] + delta_riesgo), 2))
        
    plt.figure(figsize=(7.5, 3.8), dpi=130)
    plt.plot(dias, teorica, linestyle='--', color='#94a3b8', linewidth=1.8, label='Curva Ideal Teórica')
    plt.plot(dias_hist, real_hist, marker='o', markersize=4, color='#16a34a', linewidth=2.5, label='Histórico Real Global')
    plt.plot(dias_fut, proj_actual, linestyle='--', marker='s', markersize=3, color='#ea580c', linewidth=2, label='Proyección Futura (Actual)')
    plt.plot(dias_fut, proj_optima, linestyle=':', marker='^', markersize=3, color='#2563eb', linewidth=2, label='Proyección Optimizada')
    plt.plot(dias_fut, proj_riesgo, linestyle='-.', marker='x', markersize=3, color='#ef4444', linewidth=2, label='Escenario de Pérdida / Riesgo')
    plt.axvline(x=dia_corte, color='#dc2626', linestyle='-', linewidth=1.2, alpha=0.7)
    plt.text(dia_corte + 1, 10, f'HOY (Día Prom. {dia_corte})', color='#dc2626', fontweight='bold', fontsize=8)
    plt.title("Evolución y Predicción Futura Global de la Granja (100 Días)", fontsize=10, fontweight='bold', pad=10)
    plt.xlabel("Días del Ciclo", fontsize=8)
    plt.ylabel("Peso Promedio (kg)", fontsize=8)
    plt.legend(fontsize=8, loc='upper left')
    plt.grid(True, linestyle=':', alpha=0.5)
    plt.tight_layout()
    plt.savefig(img_path)
    plt.close()

    series_real = [real_hist[dias_hist.index(d)] if d in dias_hist else None for d in dias]
    series_proj_actual = [proj_actual[dias_fut.index(d)] if d in dias_fut else None for d in dias]
    series_proj_optima = [proj_optima[dias_fut.index(d)] if d in dias_fut else None for d in dias]
    series_proj_riesgo = [proj_riesgo[dias_fut.index(d)] if d in dias_fut else None for d in dias]

    chart_data = {
        "labels": [f"Día {d}" for d in dias],
        "dias_num": dias,
        "dia_corte": dia_corte,
        "teorica": teorica,
        "real_hist": series_real,
        "proj_actual": series_proj_actual,
        "proj_optima": series_proj_optima,
        "proj_riesgo": series_proj_riesgo
    }
    return img_path, chart_data

def generar_datos_grafica_lote(lote):
    os.makedirs('static', exist_ok=True)
    id_lote = lote['id_lote']
    img_path = f'static/grafica_{id_lote}.png'
    
    dia_actual = int(lote['dia_actual'])
    peso_actual = float(lote['peso_promedio'])
    alerta = int(lote['alerta_riesgo'])
    
    dias = list(range(0, 101, 5))
    teorica = calcular_curva_teorica(dias)
    
    dias_hist = [d for d in dias if d <= dia_actual]
    if dia_actual not in dias_hist:
        dias_hist.append(dia_actual)
        dias_hist.sort()
        
    dias_fut = [d for d in dias if d >= dia_actual]
    if dia_actual not in dias_fut:
        dias_fut.insert(0, dia_actual)
        dias_fut.sort()
        
    real_hist = []
    for d in dias_hist:
        if d == dia_actual:
            real_hist.append(peso_actual)
        else:
            ratio = d / float(dia_actual) if dia_actual > 0 else 0
            w = 1.5 + (peso_actual - 1.5) * (ratio ** 1.1) + math.sin(d/3.0)*0.3
            real_hist.append(round(max(1.5, w), 2))
            
    factor_riesgo = 0.82 if alerta == 2 else (0.91 if alerta == 1 else 1.02)
    
    proj_actual = [peso_actual]
    proj_optima = [peso_actual]
    proj_riesgo = [peso_actual]
    
    for i in range(1, len(dias_fut)):
        d_prev = dias_fut[i-1]
        d_curr = dias_fut[i]
        delta_d = d_curr - d_prev
        
        gdp_base = 0.45 if d_curr < 30 else (0.75 if d_curr < 70 else 1.05)
        fluctuacion_alimento = math.sin(d_curr / 3.5) * 0.12
        
        gain_actual = (gdp_base * factor_riesgo + fluctuacion_alimento) * delta_d
        gain_optima = (gdp_base * 1.08 + abs(fluctuacion_alimento)*0.5) * delta_d
        gain_riesgo = (gdp_base * 0.48 - abs(math.sin(d_curr/3.0))*0.3) * delta_d
        
        proj_actual.append(round(proj_actual[-1] + gain_actual, 2))
        proj_optima.append(round(proj_optima[-1] + gain_optima, 2))
        proj_riesgo.append(round(max(peso_actual, proj_riesgo[-1] + gain_riesgo), 2))
        
    plt.figure(figsize=(6.5, 3.8), dpi=130)
    plt.plot(dias, teorica, linestyle='--', color='#94a3b8', linewidth=1.5, label='Curva Objetiva')
    plt.plot(dias_hist, real_hist, marker='o', markersize=4, color='#16a34a', linewidth=2.5, label=f'Real {lote["nombre_lote"]}')
    plt.plot(dias_fut, proj_actual, linestyle='--', marker='s', markersize=3, color='#ea580c', linewidth=2, label='Predicción Futura Actual')
    plt.plot(dias_fut, proj_optima, linestyle=':', marker='^', markersize=3, color='#2563eb', linewidth=2, label='Predicción con Dieta Optimizada')
    plt.plot(dias_fut, proj_riesgo, linestyle='-.', marker='x', markersize=3, color='#ef4444', linewidth=2, label='Escenario de Pérdida / Riesgo')
    plt.axvline(x=dia_actual, color='#dc2626', linestyle='-', linewidth=1.2, alpha=0.8)
    plt.text(dia_actual + 1, min(real_hist) + 2, f'HOY (Día {dia_actual})', color='#dc2626', fontweight='bold', fontsize=8)
    plt.title(f"Proyección y Fluctuación Futura: {lote['id_lote']} - {lote['nombre_lote']}", fontsize=9.5, fontweight='bold', pad=10)
    plt.xlabel("Días del Ciclo (0-100)", fontsize=8)
    plt.ylabel("Peso Promedio (kg)", fontsize=8)
    plt.legend(fontsize=7.5, loc='upper left')
    plt.grid(True, linestyle=':', alpha=0.5)
    plt.tight_layout()
    plt.savefig(img_path)
    plt.close()
    
    peso_100_actual = proj_actual[-1]
    peso_100_optimo = proj_optima[-1]
    peso_100_riesgo = proj_riesgo[-1]
    dias_restantes = 100 - dia_actual
    
    metrics = {
        "peso_100_actual": peso_100_actual,
        "peso_100_optimo": peso_100_optimo,
        "peso_100_riesgo": peso_100_riesgo,
        "dias_restantes": dias_restantes,
        "diferencia_optima": round(peso_100_optimo - peso_100_actual, 1),
        "perdida_estimada_kg": round(peso_100_actual - peso_100_riesgo, 1),
        "gdp_estimada": round((peso_100_actual - peso_actual) / max(1, dias_restantes), 2)
    }

    all_dias_union = sorted(list(set(dias + dias_hist + dias_fut)))
    series_real = [real_hist[dias_hist.index(d)] if d in dias_hist else None for d in all_dias_union]
    series_proj_actual = [proj_actual[dias_fut.index(d)] if d in dias_fut else None for d in all_dias_union]
    series_proj_optima = [proj_optima[dias_fut.index(d)] if d in dias_fut else None for d in all_dias_union]
    series_proj_riesgo = [proj_riesgo[dias_fut.index(d)] if d in dias_fut else None for d in all_dias_union]
    series_teorica = [calcular_curva_teorica([d])[0] for d in all_dias_union]

    chart_data = {
        "labels": [f"Día {d}" for d in all_dias_union],
        "dias_num": all_dias_union,
        "dia_corte": dia_actual,
        "teorica": series_teorica,
        "real_hist": series_real,
        "proj_actual": series_proj_actual,
        "proj_optima": series_proj_optima,
        "proj_riesgo": series_proj_riesgo
    }
    
    return img_path, metrics, chart_data

def generar_datos_heatmap(id_lote=None):
    hoy = datetime.now()
    dias_desde_lunes = hoy.weekday()
    lunes_semana_actual = hoy - timedelta(days=dias_desde_lunes)
    lunes_inicio = lunes_semana_actual - timedelta(weeks=51)
    
    meses_nombres = []
    fecha_curr = lunes_inicio
    ultimo_mes = ""
    for w in range(52):
        nombre_m = fecha_curr.strftime("%b")
        if nombre_m != ultimo_mes:
            meses_nombres.append(nombre_m)
            ultimo_mes = nombre_m
        fecha_curr += timedelta(days=7)
        
    semanas = 52
    dias_semana = 7
    grid = []
    
    seed = sum(ord(c) for c in (id_lote or "GLOBAL"))
    random.seed(seed)
    
    hoy_str = hoy.strftime("%Y-%m-%d")
    
    for w in range(semanas):
        columna = []
        for d in range(dias_semana):
            fecha_celda = lunes_inicio + timedelta(days=(w * 7 + d))
            fecha_str = fecha_celda.strftime("%Y-%m-%d")
            is_today = (fecha_str == hoy_str)
            is_future = (fecha_celda > hoy)
            
            log_key = f"{id_lote or 'GLOBAL'}_{fecha_str}"
            custom_log = CHECKLIST_LOGS.get(log_key)
            
            if custom_log:
                level = custom_log["level"]
                checks = custom_log["checks"]
                alimento = f"{custom_log['alimento_kg']} kg/cerdo"
                obs = custom_log.get("observacion", "Checklist realizado")
                tooltip = f"{fecha_str} | {checks}/4 Checks Realizados | Alimento: {alimento} | {obs}"
            elif is_future:
                level = 0
                checks = 0
                alimento = "Pendiente"
                tooltip = f"{fecha_str} | Día Futuro Pendiente"
            else:
                val_rand = random.random()
                if val_rand < 0.10:
                    level = 0
                    checks = 0
                    alimento = "Sin registro"
                elif val_rand < 0.35:
                    level = 1
                    checks = 1
                    alimento = "1.8 kg/cerdo"
                elif val_rand < 0.70:
                    level = 2
                    checks = 2
                    alimento = "2.4 kg/cerdo"
                elif val_rand < 0.90:
                    level = 3
                    checks = 3
                    alimento = "2.8 kg/cerdo"
                else:
                    level = 4
                    checks = 4
                    alimento = "3.1 kg/cerdo"
                tooltip = f"{fecha_str} {'(HOY)' if is_today else ''} | {checks} Verificaciones | Alimento: {alimento}"
                
            columna.append({
                "fecha": fecha_str,
                "dia_semana": d,
                "semana": w,
                "level": level,
                "checks": checks,
                "alimento": alimento,
                "is_today": is_today,
                "is_future": is_future,
                "tooltip": tooltip
            })
        grid.append(columna)
        
    return {
        "meses": meses_nombres,
        "grid": grid,
        "hoy_str": hoy_str
    }

def evaluar_y_disparar_alerta_automatica(id_lote, agua, alimento, alimento_kg, ventilacion, sanidad, checks, observacion):
    """
    Evalúa automáticamente las condiciones del chequeo y dispara alertas sin intervención humana.
    """
    df = obtener_datos()
    if id_lote not in df["id_lote"].values:
        return
    
    hora_actual = datetime.now().strftime("%H:%M")
    
    # Lógica de evaluación automática de riesgo
    nivel_alerta = 0  # Verde por defecto
    razones_alerta = []
    
    # Condición CRÍTICA: Problemas sanitarios
    if not sanidad:
        nivel_alerta = 2  # Rojo - Emergencia
        razones_alerta.append("⚠️ Fallo en sanidad")
    
    # Condición CRÍTICA: Sin agua o sin alimento
    if not agua:
        nivel_alerta = max(nivel_alerta, 2)
        razones_alerta.append("⚠️ Sin agua")
    
    if not alimento:
        nivel_alerta = max(nivel_alerta, 2)
        razones_alerta.append("⚠️ Sin alimento")
    
    # Condición MODERADA: Menos de 3 chequeos completados
    if checks < 3:
        nivel_alerta = max(nivel_alerta, 1)  # Amarillo - Aviso
        razones_alerta.append(f"⚠️ Solo {checks}/4 chequeos completados")
    
    # Condición MODERADA: Alimentación baja
    if alimento and alimento_kg < 2.0:  # Menos de 2kg
        nivel_alerta = max(nivel_alerta, 1)
        razones_alerta.append(f"⚠️ Alimento bajo ({alimento_kg}kg)")
    
    # Generar mensaje de alerta automática
    if nivel_alerta > 0:
        razon_texto = " | ".join(razones_alerta)
        estado_sanitario_nuevo = "Incidencia Sanitaria / Emergencia" if nivel_alerta == 2 else "En Observación Preventiva"
        
        log_msg = f"{hora_actual} - ALERTA AUTOMÁTICA (Nivel {nivel_alerta}): {razon_texto}"
        
        # Actualizar el lote con la alerta automática
        df.loc[df["id_lote"] == id_lote, "alerta_riesgo"] = nivel_alerta
        df.loc[df["id_lote"] == id_lote, "estado_sanitario"] = estado_sanitario_nuevo
        df.loc[df["id_lote"] == id_lote, "ultimo_horario_check"] = log_msg
        
        # Agregar a problemas si es necesario
        prob_prev = df.loc[df["id_lote"] == id_lote, "problemas"].values[0]
        if prob_prev and prob_prev != "Ninguno":
            df.loc[df["id_lote"] == id_lote, "problemas"] = f"{log_msg} | {prob_prev}"
        else:
            df.loc[df["id_lote"] == id_lote, "problemas"] = log_msg
        
        guardar_datos(df)
    else:
        # Si todo está OK, normalizar el estado
        df.loc[df["id_lote"] == id_lote, "estado_sanitario"] = "Óptimo"
        guardar_datos(df)

@app.route('/')
def index():
    filtro = request.args.get('filtro', 'All')
    df = obtener_datos()
    
    total_rojos = int((df["alerta_riesgo"] == 2).sum())
    total_amarillos = int((df["alerta_riesgo"] == 1).sum())
    
    if filtro == 'Salud':
        df_filtrado = df[df["alerta_riesgo"] > 0]
    elif filtro == 'Alimento':
        df_filtrado = df[df["estado_sanitario"].str.contains("Alimento|Temperatura", case=False, na=False)]
    else:
        df_filtrado = df
        
    img_general, chart_data = generar_datos_grafica_general(df)
    heatmap_data = generar_datos_heatmap("GLOBAL")
    
    lotes = df_filtrado.to_dict(orient='records')
    return render_template('index.html', 
                           lotes=lotes, 
                           total_rojos=total_rojos, 
                           total_amarillos=total_amarillos, 
                           filtro_actual=filtro, 
                           grafica_general=img_general,
                           chart_data=chart_data,
                           heatmap=heatmap_data)

@app.route('/alerta_rapida', methods=['POST'])
def alerta_rapida():
    id_lote = request.form.get('id_lote')
    nivel_alerta = int(request.form.get('alerta_riesgo', 2))
    reporte_emergencia = request.form.get('reporte_emergencia', '').strip()
    
    df = obtener_datos()
    if id_lote in df["id_lote"].values:
        hora_actual = datetime.now().strftime("%H:%M")
        
        if nivel_alerta == 2:
            prefix = "🚨 ALARMA DE EMERGENCIA"
            estado_s = "Incidencia Sanitaria / Emergencia"
        elif nivel_alerta == 1:
            prefix = "⚠️ AVISO PREVENTIVO"
            estado_s = "En Observación Preventiva"
        else:
            prefix = "🟢 SITUACIÓN NORMALIZADA"
            estado_s = "Óptimo / Normalizado"
            
        log_msg = f"{hora_actual} - {prefix}: {reporte_emergencia or 'Estado actualizado sin ficha técnica'}"
        
        df.loc[df["id_lote"] == id_lote, "alerta_riesgo"] = nivel_alerta
        df.loc[df["id_lote"] == id_lote, "estado_sanitario"] = estado_s
        df.loc[df["id_lote"] == id_lote, "ultimo_horario_check"] = log_msg
        
        if reporte_emergencia:
            prob_prev = df.loc[df["id_lote"] == id_lote, "problemas"].values[0]
            if prob_prev and prob_prev != "Ninguno":
                df.loc[df["id_lote"] == id_lote, "problemas"] = f"{log_msg} | {prob_prev}"
            else:
                df.loc[df["id_lote"] == id_lote, "problemas"] = log_msg
                
        guardar_datos(df)
        
    return redirect(url_for('detalle', id_lote=id_lote))

@app.route('/registrar_checklist', methods=['POST'])
def registrar_checklist():
    id_lote = request.form.get('id_lote', 'GLOBAL')
    fecha = request.form.get('fecha', datetime.now().strftime("%Y-%m-%d"))
    
    agua = True if request.form.get('agua') else False
    alimento = True if request.form.get('alimento') else False
    alimento_kg = float(request.form.get('alimento_kg', 2.5))
    ventilacion = True if request.form.get('ventilacion') else False
    sanidad = True if request.form.get('sanidad') else False
    observacion = request.form.get('observacion', 'Checklist verificado')
    
    checks = sum([agua, alimento, ventilacion, sanidad])
    level = checks  # 0 a 4
    
    log_key = f"{id_lote}_{fecha}"
    CHECKLIST_LOGS[log_key] = {
        "checks": checks,
        "level": level,
        "agua": agua,
        "alimento": alimento,
        "alimento_kg": alimento_kg,
        "ventilacion": ventilacion,
        "sanidad": sanidad,
        "observacion": observacion,
        "fecha": fecha
    }
    
    df = obtener_datos()
    if id_lote != 'GLOBAL' and id_lote in df["id_lote"].values:
        hora_actual = datetime.now().strftime("%H:%M")
        nuevo_log = f"{hora_actual} - Checklist ({checks}/4 OK): {observacion}"
        df.loc[df["id_lote"] == id_lote, "ultimo_horario_check"] = nuevo_log
        guardar_datos(df)
        
        # 🚨 DISPARA ALERTA AUTOMÁTICAMENTE SIN INTERVENCIÓN HUMANA
        evaluar_y_disparar_alerta_automatica(id_lote, agua, alimento, alimento_kg, ventilacion, sanidad, checks, observacion)
        
        return redirect(url_for('detalle', id_lote=id_lote))
        
    return redirect(url_for('index'))

@app.route('/crear_lote', methods=['POST'])
def crear_lote():
    df = obtener_datos()
    
    id_lote = request.form.get('id_lote', '').strip()
    nombre_lote = request.form.get('nombre_lote', '').strip()
    cantidad = int(request.form.get('cantidad_animales', 50))
    dia_actual = int(request.form.get('dia_actual', 1))
    peso_promedio = float(request.form.get('peso_promedio', 2.0))
    peso_esperado = float(request.form.get('peso_esperado', 2.0))
    estado = request.form.get('estado_sanitario', 'Óptimo')
    riesgo = int(request.form.get('alerta_riesgo', 0))
    registro_horario = request.form.get('registro_horario', '09:00 - Lote creado')
    problemas = request.form.get('problemas', 'Ninguno')
    pros = request.form.get('pros', 'Lote recién ingresado a ciclo')
    
    if not id_lote:
        id_lote = f"Lote-{len(df) + 1}"
    if not nombre_lote:
        nombre_lote = f"Galpón {len(df) + 1}"
        
    hora_actual = datetime.now().strftime("%H:%M")
    log_final = f"{hora_actual} - {registro_horario}"
    
    nuevo_lote = {
        "id_lote": id_lote,
        "nombre_lote": nombre_lote,
        "cantidad_animales": cantidad,
        "dia_actual": dia_actual,
        "peso_promedio": peso_promedio,
        "peso_esperado": peso_esperado,
        "estado_sanitario": estado,
        "alerta_riesgo": riesgo,
        "ultimo_horario_check": log_final,
        "problemas": problemas,
        "pros": pros
    }
    
    if id_lote in df["id_lote"].values:
        df.loc[df["id_lote"] == id_lote] = nuevo_lote
    else:
        df = pd.concat([df, pd.DataFrame([nuevo_lote])], ignore_index=True)
        
    guardar_datos(df)
    return redirect(url_for('index'))

@app.route('/detalle/<id_lote>', methods=['GET', 'POST'])
def detalle(id_lote):
    df = obtener_datos()
    
    if request.method == 'POST':
        prob = request.form.get('problemas')
        pros = request.form.get('pros')
        estado = request.form.get('estado_sanitario')
        riesgo = int(request.form.get('alerta_riesgo'))
        registro_horario = request.form.get('registro_horario')
        
        peso_promedio = float(request.form.get('peso_promedio', df.loc[df["id_lote"] == id_lote, "peso_promedio"].values[0]))
        dia_actual = int(request.form.get('dia_actual', df.loc[df["id_lote"] == id_lote, "dia_actual"].values[0]))
        cantidad_animales = int(request.form.get('cantidad_animales', df.loc[df["id_lote"] == id_lote, "cantidad_animales"].values[0]))
        peso_esperado = float(request.form.get('peso_esperado', df.loc[df["id_lote"] == id_lote, "peso_esperado"].values[0]))
        
        hora_actual = datetime.now().strftime("%H:%M")
        nuevo_log = f"{hora_actual} - {registro_horario}" if registro_horario else df.loc[df["id_lote"] == id_lote, "ultimo_horario_check"].values[0]
        
        df.loc[df["id_lote"] == id_lote, "problemas"] = prob
        df.loc[df["id_lote"] == id_lote, "pros"] = pros
        df.loc[df["id_lote"] == id_lote, "estado_sanitario"] = estado
        df.loc[df["id_lote"] == id_lote, "alerta_riesgo"] = riesgo
        df.loc[df["id_lote"] == id_lote, "peso_promedio"] = peso_promedio
        df.loc[df["id_lote"] == id_lote, "dia_actual"] = dia_actual
        df.loc[df["id_lote"] == id_lote, "cantidad_animales"] = cantidad_animales
        df.loc[df["id_lote"] == id_lote, "peso_esperado"] = peso_esperado
        df.loc[df["id_lote"] == id_lote, "ultimo_horario_check"] = nuevo_log
        
        guardar_datos(df)
        return redirect(url_for('detalle', id_lote=id_lote))
        
    lote_filtrado = df[df["id_lote"] == id_lote]
    if lote_filtrado.empty:
        return "Lote no encontrado", 404
        
    lote = lote_filtrado.iloc[0]
    
    img_path, metrics, chart_data = generar_datos_grafica_lote(lote)
    heatmap_data = generar_datos_heatmap(id_lote)
    
    return render_template('detalle.html', 
                           lote=lote, 
                           grafica=img_path, 
                           metrics=metrics, 
                           chart_data=chart_data,
                           heatmap=heatmap_data)

def abrir_navegador():
    """Abre el navegador automáticamente después de que Flask esté listo"""
    time.sleep(2)  # Esperar a que Flask inicie
    webbrowser.open('http://127.0.0.1:5000')

if __name__ == '__main__':
    # Abrir navegador en un hilo separado para no bloquear Flask
    thread_browser = threading.Thread(target=abrir_navegador, daemon=True)
    thread_browser.start()
    
    print("\n🚀 La aplicación está iniciando...")
    print("📱 Se abrirá automáticamente en tu navegador en: http://127.0.0.1:5000\n")
    app.run(debug=True)