#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ventanas Popup para Análisis Neutrosófico
Interfaz elegante con diálogos independientes

Autor: Yasmany Fernández-Fernández
Versión: 2.0 - Febrero 2026
"""

import wx
import wx.grid
import wx.html2


class VentanaTriplas(wx.Frame):
    """Ventana independiente para mostrar triplas neutrosóficas"""
    
    def __init__(self, parent, triplas, scores, rutas_info):
        super().__init__(parent, title="📊 Triplas Neutrosóficas por Ruta",
                        size=(1000, 600))
        
        self.triplas = triplas
        self.scores = scores
        self.rutas_info = rutas_info
        
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)
        
        # Título
        titulo = wx.StaticText(panel, label="Triplas Neutrosóficas ⟨T, I, F⟩")
        font_titulo = wx.Font(12, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD)
        titulo.SetFont(font_titulo)
        sizer.Add(titulo, 0, wx.ALL | wx.ALIGN_CENTER, 10)
        
        # Grid
        self.grid = wx.grid.Grid(panel)
        self.grid.CreateGrid(0, 9)
        
        headers = ["Ruta λ", "Origen", "Destino", "τ̄ (ut)", "σ (ut)", 
                  "T (Verdad)", "I (Indeter.)", "F (Falsedad)", "Score S(α)"]
        for col, header in enumerate(headers):
            self.grid.SetColLabelValue(col, header)
        
        # Llenar grid
        self._llenar_grid()
        
        sizer.Add(self.grid, 1, wx.EXPAND | wx.ALL, 10)
        
        # Botones
        sizer_btns = wx.BoxSizer(wx.HORIZONTAL)
        
        btn_excel = wx.Button(panel, label="💾 Exportar Excel")
        btn_excel.Bind(wx.EVT_BUTTON, self.on_exportar_excel)
        
        btn_cerrar = wx.Button(panel, wx.ID_CLOSE, "✖ Cerrar")
        btn_cerrar.Bind(wx.EVT_BUTTON, lambda e: self.Close())
        
        sizer_btns.Add(btn_excel, 0, wx.RIGHT, 10)
        sizer_btns.AddStretchSpacer()
        sizer_btns.Add(btn_cerrar, 0)
        
        sizer.Add(sizer_btns, 0, wx.EXPAND | wx.ALL, 10)
        
        panel.SetSizer(sizer)
        self.Centre()
    
    def _llenar_grid(self):
        """Llena el grid con las triplas"""
        triplas_ordenadas = sorted(self.triplas.items(), 
                                   key=lambda x: self.scores.get(x[0], 1.0))
        
        self.grid.AppendRows(len(triplas_ordenadas))
        
        for row, (lambda_id, tripla) in enumerate(triplas_ordenadas):
            score = self.scores.get(lambda_id, tripla.score())
            
            # Buscar info de la ruta
            ruta_info = self.rutas_info.get(str(lambda_id), {})
            origen = ruta_info.get('origen', 'N/A')
            destino = ruta_info.get('destino', 'N/A')
            tau_bar = ruta_info.get('tau_bar', 0)
            sigma = ruta_info.get('sigma', 0)
            
            self.grid.SetCellValue(row, 0, str(lambda_id))
            self.grid.SetCellValue(row, 1, origen)
            self.grid.SetCellValue(row, 2, destino)
            self.grid.SetCellValue(row, 3, f"{tau_bar:.2f}")
            self.grid.SetCellValue(row, 4, f"{sigma:.2f}")
            self.grid.SetCellValue(row, 5, f"{tripla.T:.6f}")
            self.grid.SetCellValue(row, 6, f"{tripla.I:.6f}")
            self.grid.SetCellValue(row, 7, f"{tripla.F:.6f}")
            self.grid.SetCellValue(row, 8, f"{score:.6f}")
            
            # Colorear según score
            if score < 0.7:
                self.grid.SetCellBackgroundColour(row, 8, wx.Colour(231, 76, 60))
                self.grid.SetCellTextColour(row, 8, wx.WHITE)
            elif score < 0.85:
                self.grid.SetCellBackgroundColour(row, 8, wx.Colour(243, 156, 18))
        
        self.grid.AutoSizeColumns()
    
    def on_exportar_excel(self, event):
        """Exporta solo las triplas a Excel"""
        dlg = wx.FileDialog(
            self,
            message="Guardar triplas",
            defaultFile="triplas_neutrosoficas.xlsx",
            wildcard="Excel files (*.xlsx)|*.xlsx",
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT
        )
        
        if dlg.ShowModal() == wx.ID_OK:
            filepath = dlg.GetPath()
            try:
                import openpyxl
                from openpyxl.styles import Font, PatternFill, Alignment
                
                wb = openpyxl.Workbook()
                ws = wb.active
                ws.title = "Triplas Neutrosóficas"
                
                # Headers
                headers = ["Ruta λ", "Origen", "Destino", "τ̄ (ut)", "σ (ut)", 
                          "T", "I", "F", "Score"]
                for col, header in enumerate(headers, 1):
                    cell = ws.cell(row=1, column=col, value=header)
                    cell.font = Font(bold=True, color="FFFFFF")
                    cell.fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
                    cell.alignment = Alignment(horizontal="center")
                
                # Datos
                for row in range(self.grid.GetNumberRows()):
                    for col in range(9):
                        value = self.grid.GetCellValue(row, col)
                        try:
                            value = float(value)
                        except:
                            pass
                        ws.cell(row=row+2, column=col+1, value=value)
                
                wb.save(filepath)
                wx.MessageBox(f"Triplas exportadas a:\n{filepath}", "Exportación exitosa",
                             wx.OK | wx.ICON_INFORMATION)
            except Exception as e:
                wx.MessageBox(f"Error al exportar:\n{str(e)}", "Error", wx.OK | wx.ICON_ERROR)
        
        dlg.Destroy()


class VentanaCertificado(wx.Frame):
    """Ventana independiente para mostrar certificado de factibilidad"""
    
    def __init__(self, parent, certificado, perfil):
        super().__init__(parent, title="✅ Certificado de Factibilidad Neutrosófico",
                        size=(800, 500))
        
        self.certificado = certificado
        self.perfil = perfil
        
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)
        
        # Título
        titulo = wx.StaticText(panel, label="Certificado de Factibilidad (Theorem 4.7)")
        font_titulo = wx.Font(12, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD)
        titulo.SetFont(font_titulo)
        sizer.Add(titulo, 0, wx.ALL | wx.ALIGN_CENTER, 10)
        
        # Grid del certificado
        self.grid_cert = wx.grid.Grid(panel)
        self.grid_cert.CreateGrid(4, 3)
        self.grid_cert.SetColLabelValue(0, "Componente")
        self.grid_cert.SetColLabelValue(1, "Valor")
        self.grid_cert.SetColLabelValue(2, "Interpretación")
        
        # T
        self.grid_cert.SetCellValue(0, 0, "T (Verdad/Confianza)")
        self.grid_cert.SetCellValue(0, 1, f"{certificado.T:.6f}")
        self.grid_cert.SetCellValue(0, 2, f"{certificado.T*100:.2f}% de confianza en factibilidad temporal")
        self.grid_cert.SetCellBackgroundColour(0, 0, wx.Colour(39, 174, 96))
        self.grid_cert.SetCellTextColour(0, 0, wx.WHITE)
        
        # I
        self.grid_cert.SetCellValue(1, 0, "I (Indeterminación)")
        self.grid_cert.SetCellValue(1, 1, f"{certificado.I:.6f}")
        self.grid_cert.SetCellValue(1, 2, f"{certificado.I*100:.4f}% región protegida pero no resuelta")
        self.grid_cert.SetCellBackgroundColour(1, 0, wx.Colour(241, 196, 15))
        
        # F
        self.grid_cert.SetCellValue(2, 0, "F (Falsedad/Riesgo)")
        self.grid_cert.SetCellValue(2, 1, f"{certificado.F:.6f}")
        self.grid_cert.SetCellValue(2, 2, f"{certificado.F*100:.4f}% riesgo residual de violación")
        self.grid_cert.SetCellBackgroundColour(2, 0, wx.Colour(192, 57, 43))
        self.grid_cert.SetCellTextColour(2, 0, wx.WHITE)
        
        # Score
        self.grid_cert.SetCellValue(3, 0, "Score S(α)")
        self.grid_cert.SetCellValue(3, 1, f"{certificado.score():.6f}")
        self.grid_cert.SetCellValue(3, 2, "Puntuación global de robustez")
        self.grid_cert.SetCellBackgroundColour(3, 0, wx.Colour(52, 152, 219))
        self.grid_cert.SetCellTextColour(3, 0, wx.WHITE)
        
        self.grid_cert.SetColSize(2, 400)
        self.grid_cert.AutoSizeRows()
        
        sizer.Add(self.grid_cert, 0, wx.EXPAND | wx.ALL, 10)
        
        # Parámetros
        lbl_params = wx.StaticText(panel, label="Parámetros del Certificado")
        lbl_params.SetFont(wx.Font(10, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
        sizer.Add(lbl_params, 0, wx.ALL, 10)
        
        self.grid_params = wx.grid.Grid(panel)
        self.grid_params.CreateGrid(4, 2)
        self.grid_params.SetColLabelValue(0, "Parámetro")
        self.grid_params.SetColLabelValue(1, "Valor")
        
        params = [
            ("Presupuesto Γ^n", f"{perfil.get('Gamma_n_usado', 0):.2f}"),
            ("Número de rutas |Λ|", str(perfil.get('n_rutas', 0))),
            ("Ratio Γ^n/|Λ|", f"{perfil.get('Gamma_n_usado', 0) / perfil.get('n_rutas', 1):.6f}"),
            ("Horizonte T_max", "N/A")  # Se puede agregar si está disponible
        ]
        
        for row, (param, valor) in enumerate(params):
            self.grid_params.SetCellValue(row, 0, param)
            self.grid_params.SetCellValue(row, 1, valor)
        
        self.grid_params.AutoSizeColumns()
        
        sizer.Add(self.grid_params, 0, wx.EXPAND | wx.ALL, 10)
        
        # Botón cerrar
        btn_cerrar = wx.Button(panel, wx.ID_CLOSE, "✖ Cerrar")
        btn_cerrar.Bind(wx.EVT_BUTTON, lambda e: self.Close())
        sizer.Add(btn_cerrar, 0, wx.ALIGN_CENTER | wx.ALL, 10)
        
        panel.SetSizer(sizer)
        self.Centre()


class VentanaGrafico(wx.Frame):
    """Ventana independiente para mostrar un gráfico"""
    
    def __init__(self, parent, titulo, imagen_path):
        super().__init__(parent, title=titulo, size=(900, 700))
        
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)
        
        # Cargar y mostrar imagen
        try:
            img = wx.Image(imagen_path, wx.BITMAP_TYPE_PNG)
            
            # Escalar si es muy grande
            max_width = 850
            max_height = 600
            
            if img.GetWidth() > max_width or img.GetHeight() > max_height:
                scale = min(max_width / img.GetWidth(), max_height / img.GetHeight())
                new_width = int(img.GetWidth() * scale)
                new_height = int(img.GetHeight() * scale)
                img = img.Scale(new_width, new_height, wx.IMAGE_QUALITY_HIGH)
            
            bitmap = wx.Bitmap(img)
            static_bitmap = wx.StaticBitmap(panel, -1, bitmap)
            sizer.Add(static_bitmap, 1, wx.ALL | wx.ALIGN_CENTER, 20)
            
        except Exception as e:
            error_text = wx.StaticText(panel, label=f"Error al cargar imagen:\n{str(e)}")
            sizer.Add(error_text, 1, wx.ALL | wx.ALIGN_CENTER, 20)
        
        # Botones
        sizer_btns = wx.BoxSizer(wx.HORIZONTAL)
        
        btn_guardar = wx.Button(panel, label="💾 Guardar Como...")
        btn_guardar.Bind(wx.EVT_BUTTON, lambda e: self.on_guardar(imagen_path))
        
        btn_cerrar = wx.Button(panel, wx.ID_CLOSE, "✖ Cerrar")
        btn_cerrar.Bind(wx.EVT_BUTTON, lambda e: self.Close())
        
        sizer_btns.Add(btn_guardar, 0, wx.RIGHT, 10)
        sizer_btns.AddStretchSpacer()
        sizer_btns.Add(btn_cerrar, 0)
        
        sizer.Add(sizer_btns, 0, wx.EXPAND | wx.ALL, 10)
        
        panel.SetSizer(sizer)
        self.Centre()
    
    def on_guardar(self, imagen_path):
        """Guarda el gráfico en ubicación elegida"""
        import os
        import shutil
        
        nombre_original = os.path.basename(imagen_path)
        
        dlg = wx.FileDialog(
            self,
            message="Guardar gráfico",
            defaultFile=nombre_original,
            wildcard="PNG files (*.png)|*.png",
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT
        )
        
        if dlg.ShowModal() == wx.ID_OK:
            dest_path = dlg.GetPath()
            try:
                shutil.copy2(imagen_path, dest_path)
                wx.MessageBox(f"Gráfico guardado en:\n{dest_path}", "Guardado exitoso",
                             wx.OK | wx.ICON_INFORMATION)
            except Exception as e:
                wx.MessageBox(f"Error al guardar:\n{str(e)}", "Error", wx.OK | wx.ICON_ERROR)
        
        dlg.Destroy()


class VentanaInterpretacion(wx.Frame):
    """Ventana independiente para mostrar interpretación adaptativa"""
    
    def __init__(self, parent, interpretacion_text):
        super().__init__(parent, title="📋 Interpretación Neutrosófica para el Decisor",
                        size=(1000, 700))
        
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)
        
        # Título
        titulo = wx.StaticText(panel, label="Interpretación Neutrosófica Adaptativa")
        font_titulo = wx.Font(12, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD)
        titulo.SetFont(font_titulo)
        sizer.Add(titulo, 0, wx.ALL | wx.ALIGN_CENTER, 10)
        
        # Texto con scroll
        self.text_ctrl = wx.TextCtrl(panel, 
                                     style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_WORDWRAP,
                                     value=interpretacion_text)
        font_mono = wx.Font(9, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)
        self.text_ctrl.SetFont(font_mono)
        
        sizer.Add(self.text_ctrl, 1, wx.EXPAND | wx.ALL, 10)
        
        # Botones
        sizer_btns = wx.BoxSizer(wx.HORIZONTAL)
        
        btn_copiar = wx.Button(panel, label="📋 Copiar al Portapapeles")
        btn_copiar.Bind(wx.EVT_BUTTON, self.on_copiar)
        
        btn_guardar = wx.Button(panel, label="💾 Guardar TXT")
        btn_guardar.Bind(wx.EVT_BUTTON, self.on_guardar)
        
        btn_cerrar = wx.Button(panel, wx.ID_CLOSE, "✖ Cerrar")
        btn_cerrar.Bind(wx.EVT_BUTTON, lambda e: self.Close())
        
        sizer_btns.Add(btn_copiar, 0, wx.RIGHT, 10)
        sizer_btns.Add(btn_guardar, 0, wx.RIGHT, 10)
        sizer_btns.AddStretchSpacer()
        sizer_btns.Add(btn_cerrar, 0)
        
        sizer.Add(sizer_btns, 0, wx.EXPAND | wx.ALL, 10)
        
        panel.SetSizer(sizer)
        self.Centre()
    
    def on_copiar(self, event):
        """Copia texto al portapapeles"""
        if wx.TheClipboard.Open():
            wx.TheClipboard.SetData(wx.TextDataObject(self.text_ctrl.GetValue()))
            wx.TheClipboard.Close()
            wx.MessageBox("Texto copiado al portapapeles", "Copiado", wx.OK | wx.ICON_INFORMATION)
    
    def on_guardar(self, event):
        """Guarda interpretación como TXT"""
        dlg = wx.FileDialog(
            self,
            message="Guardar interpretación",
            defaultFile="interpretacion_neutrosofica.txt",
            wildcard="Text files (*.txt)|*.txt",
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT
        )
        
        if dlg.ShowModal() == wx.ID_OK:
            filepath = dlg.GetPath()
            try:
                with open(filepath, 'w', encoding='utf-8') as f:
                    f.write(self.text_ctrl.GetValue())
                wx.MessageBox(f"Interpretación guardada en:\n{filepath}", "Guardado exitoso",
                             wx.OK | wx.ICON_INFORMATION)
            except Exception as e:
                wx.MessageBox(f"Error al guardar:\n{str(e)}", "Error", wx.OK | wx.ICON_ERROR)
        
        dlg.Destroy()
